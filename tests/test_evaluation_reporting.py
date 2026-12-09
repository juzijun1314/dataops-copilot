import asyncio
from decimal import Decimal
from uuid import uuid4

import pytest

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.clients.llm_client import LLMUsage
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import AgentQualityEvaluator, AgentQualityJudgment
from app.evaluation.reporting import EvaluationRunReportService
from app.evaluation.results import (
    EvaluationCasePerformance,
    EvaluationCaseResult,
    InMemoryEvaluationCaseResultRepository,
)
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunConfig,
    EvaluationRunService,
    EvaluationRunStatus,
    InMemoryEvaluationRunRepository,
    TokenPricingSnapshot,
)


class AnswerJudge:
    async def judge(self, *, candidate_answer: str, **kwargs):
        score = 0.0 if candidate_answer == "wrong" else 1.0
        return AgentQualityJudgment(
            root_cause_correctness_score=1.0,
            answer_correctness_score=score,
            groundedness_score=1.0,
            diagnosed_root_cause="root cause",
            rationale="answer comparison",
        )


def make_result(
    run_id,
    version_id,
    case: AgentEvaluationCase,
    answer: str,
    duration_ms: float = 100.0,
) -> EvaluationCaseResult:
    agent_result = LangGraphAgentRunResult(
        thread_id=f"evaluation:{run_id}:{case.case_id}",
        final_answer=answer,
        steps=[],
        trace=[
            AgentTraceEvent(
                sequence=1,
                step=1,
                kind=AgentEventKind.FINAL_ANSWER,
                name="final_answer",
                data={"answer": answer},
            )
        ],
        total_tokens=1,
    )
    evaluation = asyncio.run(
        AgentCaseEvaluator(AgentQualityEvaluator(AnswerJudge())).evaluate(
            case,
            agent_result.trace,
            agent_result.final_answer,
        )
    )
    return EvaluationCaseResult(
        run_id=run_id,
        dataset_version_id=version_id,
        case_key=case.case_id,
        task_id=uuid4(),
        agent_result=agent_result,
        evaluation=evaluation,
        performance=EvaluationCasePerformance(
            agent_duration_ms=duration_ms,
            evaluation_duration_ms=duration_ms / 2,
            total_duration_ms=duration_ms * 1.5,
        ),
    )


def test_report_uses_strict_pass_rate_as_primary_regression_metric() -> None:
    cases = [
        AgentEvaluationCase(
            case_id=f"case-{index}",
            question=f"question {index}",
            maximum_tool_calls=0,
            expected_root_cause="root cause",
            reference_answer="correct",
        )
        for index in range(1, 5)
    ]
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(), version_number=1, cases=cases
    )
    run_repository = InMemoryEvaluationRunRepository()
    started = EvaluationRunService(run_repository).start(
        version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )
    run_repository.update_status_projection(
        started.run.id,
        {
            case_run.id: (
                EvaluationCaseRunStatus.ERROR
                if case_run.case_key == "case-4"
                else EvaluationCaseRunStatus.COMPLETED
            )
            for case_run in started.case_runs
        },
        EvaluationRunStatus.COMPLETED_WITH_ERRORS,
        started.run.started_at,
    )
    result_repository = InMemoryEvaluationCaseResultRepository()
    result_repository.save(
        make_result(started.run.id, version.id, cases[0], "correct", 100.0)
    )
    result_repository.save(
        make_result(started.run.id, version.id, cases[1], "correct", 200.0)
    )
    result_repository.save(
        make_result(started.run.id, version.id, cases[2], "wrong", 300.0)
    )

    report = EvaluationRunReportService(
        run_repository, result_repository
    ).get_report(started.run.id)

    assert report.total_cases == 4
    assert report.evaluated_cases == 3
    assert report.passed_cases == 2
    assert report.failed_cases == 1
    assert report.error_cases == 1
    assert report.execution_coverage == pytest.approx(0.75)
    assert report.pass_rate_on_evaluated == pytest.approx(2 / 3)
    assert report.strict_pass_rate == pytest.approx(0.5)
    assert report.failed_stage_counts == {"answer_correctness": 1}
    assert report.primary_failure_stage_counts == {"answer_correctness": 1}
    assert report.total_agent_tokens == 3
    assert report.average_agent_tokens == 1.0
    assert report.performance_sample_count == 3
    assert report.average_agent_duration_ms == pytest.approx(200.0)
    assert report.p95_agent_duration_ms == pytest.approx(300.0)
    assert report.average_evaluation_duration_ms == pytest.approx(100.0)
    assert report.p95_evaluation_duration_ms == pytest.approx(150.0)
    assert report.average_case_duration_ms == pytest.approx(300.0)
    assert report.p95_case_duration_ms == pytest.approx(450.0)


def test_report_calculates_agent_and_judge_cost_from_run_snapshot() -> None:
    case = AgentEvaluationCase(
        case_id="cost-case",
        question="question",
        maximum_tool_calls=0,
        expected_root_cause="root cause",
        reference_answer="correct",
    )
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(), version_number=1, cases=[case]
    )
    run_repository = InMemoryEvaluationRunRepository()
    started = EvaluationRunService(run_repository).start(
        version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
            pricing_currency="cny",
            agent_pricing_snapshot=TokenPricingSnapshot(
                input_per_million_tokens=Decimal("1"),
                output_per_million_tokens=Decimal("2"),
            ),
            judge_pricing_snapshot=TokenPricingSnapshot(
                input_per_million_tokens=Decimal("3"),
                output_per_million_tokens=Decimal("4"),
            ),
        ),
    )
    result = make_result(started.run.id, version.id, case, "correct")
    result.agent_result.usage = LLMUsage(
        input_tokens=1_000_000,
        output_tokens=500_000,
        total_tokens=1_500_000,
    )
    result.evaluation.quality.judge_usage = LLMUsage(
        input_tokens=200_000,
        output_tokens=100_000,
        total_tokens=300_000,
    )
    result_repository = InMemoryEvaluationCaseResultRepository()
    result_repository.save(result)

    report = EvaluationRunReportService(
        run_repository, result_repository
    ).get_report(started.run.id)

    assert report.pricing_currency == "CNY"
    assert report.agent_usage_sample_count == 1
    assert report.judge_usage_sample_count == 1
    assert report.total_agent_input_tokens == 1_000_000
    assert report.total_agent_output_tokens == 500_000
    assert report.total_judge_input_tokens == 200_000
    assert report.total_judge_output_tokens == 100_000
    assert report.total_agent_cost == Decimal("2")
    assert report.total_judge_cost == Decimal("1")
    assert report.total_cost == Decimal("3")
