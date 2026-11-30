import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.clients.llm_client import LLMUsage
from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base, TaskRecord
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import (
    AgentQualityEvaluator,
    AgentQualityJudgment,
)
from app.evaluation.repository import (
    SqlAlchemyEvaluationCaseResultRepository,
    SqlAlchemyEvaluationDatasetRepository,
    SqlAlchemyEvaluationRunRepository,
)
from app.evaluation.results import EvaluationCasePerformance, EvaluationCaseResult
from app.evaluation.runs import (
    EvaluationRunConfig,
    EvaluationRunService,
    TokenPricingSnapshot,
)
from app.tasks.models import TaskStatus


class PassingJudge:
    async def judge(self, **kwargs) -> AgentQualityJudgment:
        return AgentQualityJudgment(
            root_cause_correctness_score=1.0,
            answer_correctness_score=1.0,
            groundedness_score=1.0,
            diagnosed_root_cause="Consumer throughput is low.",
            rationale="All configured checks pass.",
        )


def test_sql_result_repository_round_trips_agent_snapshot_and_verdict() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    dataset_service = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    )
    created = dataset_service.create_dataset(
        "DataOps diagnostics",
        [
            AgentEvaluationCase(
                case_id="case-1",
                question="Why is Kafka backlogged?",
                maximum_tool_calls=0,
                expected_root_cause="Consumer throughput is low.",
                reference_answer="Scale consumers.",
            )
        ],
    )
    started = EvaluationRunService(
        SqlAlchemyEvaluationRunRepository(session_factory)
    ).start(
        created.initial_version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
            pricing_currency="CNY",
            agent_pricing_snapshot=TokenPricingSnapshot(
                input_per_million_tokens=Decimal("0.1"),
                output_per_million_tokens=Decimal("0.2"),
            ),
            judge_pricing_snapshot=TokenPricingSnapshot(
                input_per_million_tokens=Decimal("0.3"),
                output_per_million_tokens=Decimal("0.4"),
            ),
        ),
    )
    loaded_run = SqlAlchemyEvaluationRunRepository(session_factory).get_run(
        started.run.id
    )
    assert loaded_run is not None
    assert loaded_run.run.config == started.run.config
    task_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory.begin() as session:
        session.add(
            TaskRecord(
                id=task_id,
                trace_id=uuid4().hex,
                name="evaluation.case",
                payload={},
                idempotency_key=f"evaluation:{started.run.id}:case-1",
                status=TaskStatus.RUNNING,
                version=3,
                created_at=now,
                updated_at=now,
            )
        )

    agent_result = LangGraphAgentRunResult(
        thread_id=f"evaluation:{started.run.id}:case-1",
        final_answer="Scale consumers.",
        steps=[],
        trace=[
            AgentTraceEvent(
                sequence=1,
                step=1,
                kind=AgentEventKind.FINAL_ANSWER,
                name="final_answer",
                data={"answer": "Scale consumers."},
            )
        ],
        total_tokens=12,
        usage=LLMUsage(
            input_tokens=9,
            output_tokens=3,
            total_tokens=12,
        ),
    )
    evaluation = asyncio.run(
        AgentCaseEvaluator(AgentQualityEvaluator(PassingJudge())).evaluate(
            created.initial_version.cases[0],
            agent_result.trace,
            agent_result.final_answer,
        )
    )
    repository = SqlAlchemyEvaluationCaseResultRepository(session_factory)
    repository.save(
        EvaluationCaseResult(
            run_id=started.run.id,
            dataset_version_id=created.initial_version.id,
            case_key="case-1",
            task_id=task_id,
            agent_result=agent_result,
            evaluation=evaluation,
            performance=EvaluationCasePerformance(
                agent_duration_ms=120.0,
                evaluation_duration_ms=30.0,
                total_duration_ms=150.0,
            ),
        )
    )

    loaded = repository.get(started.run.id, "case-1")

    assert loaded is not None
    assert loaded.task_id == task_id
    assert loaded.agent_result == agent_result
    assert loaded.agent_result.usage == LLMUsage(
        input_tokens=9,
        output_tokens=3,
        total_tokens=12,
    )
    assert loaded.evaluation == evaluation
    assert loaded.evaluation.passed is True
    assert loaded.performance == EvaluationCasePerformance(
        agent_duration_ms=120.0,
        evaluation_duration_ms=30.0,
        total_duration_ms=150.0,
    )
    assert repository.list_by_run(started.run.id) == [loaded]
    engine.dispose()
