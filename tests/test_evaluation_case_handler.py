import asyncio
from uuid import uuid4

import pytest

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.case_evaluator import AgentCaseEvaluator, EvaluationStage
from app.evaluation.case_handler import EvaluationCaseTaskHandler
from app.evaluation.datasets import (
    EvaluationDatasetService,
    InMemoryEvaluationDatasetRepository,
)
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import (
    AgentQualityEvaluator,
    AgentQualityJudgment,
)
from app.evaluation.results import InMemoryEvaluationCaseResultRepository
from app.evaluation.results import EvaluationCaseResultConflictError
from app.observability.models import TraceContext
from app.tasks.execution import TaskCommandExecutor, TaskSubmissionService
from app.tasks.models import TaskCreate, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class RecordingAgent:
    def __init__(self) -> None:
        self.user_inputs: list[str] = []

    async def run(self, *, user_input: str, thread_id=None, **kwargs):
        self.user_inputs.append(user_input)
        return LangGraphAgentRunResult(
            thread_id=thread_id,
            final_answer="A plausible but wrong answer.",
            steps=[],
            trace=[
                AgentTraceEvent(
                    sequence=1,
                    step=1,
                    kind=AgentEventKind.FINAL_ANSWER,
                    name="final_answer",
                    data={"answer": "A plausible but wrong answer."},
                )
            ],
            total_tokens=10,
        )


class FailingAnswerJudge:
    async def judge(self, **kwargs) -> AgentQualityJudgment:
        return AgentQualityJudgment(
            root_cause_correctness_score=1.0,
            answer_correctness_score=0.0,
            groundedness_score=1.0,
            diagnosed_root_cause="The expected root cause.",
            rationale="The answer does not match the reference.",
        )


def test_worker_reloads_case_and_keeps_task_success_separate_from_verdict() -> None:
    dataset_service = EvaluationDatasetService(
        InMemoryEvaluationDatasetRepository()
    )
    created = dataset_service.create_dataset(
        "trusted dataset",
        [
            AgentEvaluationCase(
                case_id="case-1",
                question="trusted database question",
                maximum_tool_calls=0,
                expected_root_cause="The expected root cause.",
                reference_answer="The expected reference answer.",
            )
        ],
    )
    run_id = uuid4()
    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(
            name="evaluation.case",
            payload={
                "evaluation_run_id": str(run_id),
                "dataset_version_id": str(created.initial_version.id),
                "case_key": "case-1",
                # Simulate an old or tampered message. The handler must ignore it.
                "query": "untrusted queue question",
            },
        )
    )
    agent = RecordingAgent()
    results = InMemoryEvaluationCaseResultRepository()
    handler = EvaluationCaseTaskHandler(
        agent,
        dataset_service,
        AgentCaseEvaluator(AgentQualityEvaluator(FailingAnswerJudge())),
        results,
    )

    work_result = asyncio.run(
        TaskCommandExecutor(task_service, handler).execute(submitted.task.id)
    )

    assert agent.user_inputs == ["trusted database question"]
    assert work_result.status is TaskStatus.SUCCESS
    stored = results.get(run_id, "case-1")
    assert stored is not None
    assert stored.evaluation.passed is False
    assert stored.evaluation.failed_stages == [
        EvaluationStage.ANSWER_CORRECTNESS
    ]
    assert stored.performance is not None
    assert stored.performance.agent_duration_ms >= 0
    assert stored.performance.evaluation_duration_ms >= 0
    assert stored.performance.total_duration_ms >= (
        stored.performance.agent_duration_ms
    )
    assert task_service.get_result(submitted.task.id) is not None

    # Simulate recovery after the evaluation result was committed but before
    # Task completion. The durable Agent snapshot avoids a second model call.
    asyncio.run(
        handler.execute(
            task_service.get(submitted.task.id),
            TraceContext(trace_id=submitted.task.trace_id, attempt_id=uuid4()),
        )
    )
    assert agent.user_inputs == ["trusted database question"]

    duplicate_task = TaskSubmissionService(task_service).submit(
        TaskCreate(
            name="evaluation.case",
            payload={
                "evaluation_run_id": str(run_id),
                "dataset_version_id": str(created.initial_version.id),
                "case_key": "case-1",
            },
        )
    ).task
    with pytest.raises(EvaluationCaseResultConflictError):
        asyncio.run(
            handler.execute(
                duplicate_task,
                TraceContext(trace_id=duplicate_task.trace_id, attempt_id=uuid4()),
            )
        )


def test_handler_rejects_invalid_pointer_before_calling_agent() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(
            name="evaluation.case",
            payload={
                "evaluation_run_id": "not-a-uuid",
                "dataset_version_id": str(uuid4()),
                "case_key": "case-1",
            },
        )
    )
    agent = RecordingAgent()
    handler = EvaluationCaseTaskHandler(
        agent,
        EvaluationDatasetService(InMemoryEvaluationDatasetRepository()),
        AgentCaseEvaluator(AgentQualityEvaluator(FailingAnswerJudge())),
        InMemoryEvaluationCaseResultRepository(),
    )

    result = asyncio.run(
        TaskCommandExecutor(task_service, handler).execute(submitted.task.id)
    )

    assert result.status is TaskStatus.FAILED
    assert agent.user_inputs == []
    assert "evaluation_run_id must be a UUID" in (result.error or "")
