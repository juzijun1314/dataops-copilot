import asyncio
from uuid import uuid4

import pytest

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.comparison import EvaluationRunComparisonService
from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import AgentQualityEvaluator, AgentQualityJudgment
from app.evaluation.results import (
    EvaluationCaseResult,
    InMemoryEvaluationCaseResultRepository,
)
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunConfig,
    EvaluationRunService,
    EvaluationRunStatus,
    InMemoryEvaluationRunRepository,
)


class BooleanJudge:
    async def judge(self, *, candidate_answer: str, **kwargs):
        score = 1.0 if candidate_answer == "pass" else 0.0
        return AgentQualityJudgment(
            root_cause_correctness_score=score,
            answer_correctness_score=score,
            groundedness_score=score,
            diagnosed_root_cause="root cause",
            rationale="deterministic test judgment",
        )


def result_for(run_id, version_id, case, passed):
    answer = "pass" if passed else "fail"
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
        AgentCaseEvaluator(AgentQualityEvaluator(BooleanJudge())).evaluate(
            case, agent_result.trace, answer
        )
    )
    return EvaluationCaseResult(
        run_id=run_id,
        dataset_version_id=version_id,
        case_key=case.case_id,
        task_id=uuid4(),
        agent_result=agent_result,
        evaluation=evaluation,
    )


def complete_run(repository, version, config):
    started = EvaluationRunService(repository).start(version, config)
    repository.update_status_projection(
        started.run.id,
        {
            case_run.id: EvaluationCaseRunStatus.COMPLETED
            for case_run in started.case_runs
        },
        EvaluationRunStatus.COMPLETED,
        started.run.started_at,
    )
    return started


def test_comparison_separates_quality_regressions_from_execution_errors() -> None:
    cases = [
        AgentEvaluationCase(
            case_id=f"case-{index}",
            question=f"question {index}",
            maximum_tool_calls=0,
            expected_root_cause="root cause",
            reference_answer="pass",
        )
        for index in range(1, 5)
    ]
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(), version_number=1, cases=cases
    )
    config = EvaluationRunConfig(
        model_version="model-a",
        prompt_version="prompt-v1",
        agent_version="agent-v1",
        judge_version="judge-v1",
    )
    runs = InMemoryEvaluationRunRepository()
    baseline = complete_run(runs, version, config)
    candidate = complete_run(
        runs,
        version,
        config.model_copy(update={"model_version": "model-b"}),
    )
    results = InMemoryEvaluationCaseResultRepository()
    for case, passed in zip(cases, [True, False, True, True], strict=True):
        results.save(result_for(baseline.run.id, version.id, case, passed))
    # case-1 regresses, case-2 improves, case-3 is unchanged pass, and
    # candidate case-4 has no result because its execution failed.
    for case, passed in zip(cases[:3], [False, True, True], strict=True):
        results.save(result_for(candidate.run.id, version.id, case, passed))
    candidate_loaded = runs.get_run(candidate.run.id)
    assert candidate_loaded is not None
    runs.update_status_projection(
        candidate.run.id,
        {
            item.id: (
                EvaluationCaseRunStatus.ERROR
                if item.case_key == "case-4"
                else EvaluationCaseRunStatus.COMPLETED
            )
            for item in candidate_loaded.case_runs
        },
        EvaluationRunStatus.COMPLETED_WITH_ERRORS,
        candidate.run.started_at,
    )

    comparison = EvaluationRunComparisonService(runs, results).compare(
        baseline.run.id, candidate.run.id
    )

    assert comparison.quality_regressions == ["case-1"]
    assert comparison.quality_improvements == ["case-2"]
    assert comparison.unchanged_passed == ["case-3"]
    assert comparison.new_execution_errors == ["case-4"]
    assert comparison.strict_pass_rate_delta == pytest.approx(-0.25)
    assert comparison.execution_coverage_delta == pytest.approx(-0.25)


def test_comparison_rejects_different_dataset_versions() -> None:
    case = AgentEvaluationCase(case_id="case-1", question="question")
    dataset_id = uuid4()
    v1 = EvaluationDatasetVersion(
        dataset_id=dataset_id, version_number=1, cases=[case]
    )
    v2 = EvaluationDatasetVersion(
        dataset_id=dataset_id, version_number=2, cases=[case]
    )
    config = EvaluationRunConfig(
        model_version="model-a",
        prompt_version="prompt-v1",
        agent_version="agent-v1",
        judge_version="judge-v1",
    )
    runs = InMemoryEvaluationRunRepository()
    baseline = complete_run(runs, v1, config)
    candidate = complete_run(runs, v2, config)

    with pytest.raises(ValueError, match="same dataset version"):
        EvaluationRunComparisonService(
            runs, InMemoryEvaluationCaseResultRepository()
        ).compare(baseline.run.id, candidate.run.id)
