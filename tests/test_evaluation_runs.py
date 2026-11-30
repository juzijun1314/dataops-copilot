from uuid import UUID, uuid4

import pytest

from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunConfig,
    EvaluationRunDispatcher,
    EvaluationRunService,
    EvaluationRunStatus,
    InMemoryEvaluationRunRepository,
)
from app.evaluation.task_submitter import TaskServiceEvaluationCaseSubmitter
from app.tasks.execution import TaskSubmissionService
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class RecordingSubmitter:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def submit(self, **kwargs) -> UUID:
        self.calls.append(kwargs)
        return uuid4()


def test_run_creates_one_independent_task_per_case() -> None:
    dataset_version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=2,
        cases=[
            AgentEvaluationCase(case_id="case-1", question="question 1"),
            AgentEvaluationCase(case_id="case-2", question="question 2"),
            AgentEvaluationCase(case_id="case-3", question="question 3"),
        ],
    )
    submitter = RecordingSubmitter()
    repository = InMemoryEvaluationRunRepository()
    service = EvaluationRunService(repository)

    started = service.start(
        dataset_version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )

    assert started.run.status is EvaluationRunStatus.QUEUED
    assert started.run.dataset_version_id == dataset_version.id
    assert len(started.case_runs) == 3
    assert all(item.task_id is None for item in started.case_runs)
    assert len(repository.list_pending_dispatches()) == 3
    assert submitter.calls == []

    assert EvaluationRunDispatcher(repository, submitter).dispatch_once() == (3, 0)

    dispatched = repository.get_run(started.run.id)
    assert dispatched is not None
    assert dispatched.run.status is EvaluationRunStatus.RUNNING
    assert len({item.task_id for item in dispatched.case_runs}) == 3
    assert all(
        item.status is EvaluationCaseRunStatus.QUEUED
        for item in dispatched.case_runs
    )
    assert [call["case_key"] for call in submitter.calls] == [
        "case-1",
        "case-2",
        "case-3",
    ]
    assert all("question" not in call for call in submitter.calls)
    assert repository.list_pending_dispatches() == []


def test_dispatch_recovers_after_task_creation_before_outbox_marking() -> None:
    class FailFirstMarkRepository(InMemoryEvaluationRunRepository):
        fail_first_mark = True

        def mark_dispatched(self, *args, **kwargs) -> None:
            if self.fail_first_mark:
                self.fail_first_mark = False
                raise RuntimeError("process crashed before outbox marking")
            super().mark_dispatched(*args, **kwargs)

    version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=1,
        cases=[AgentEvaluationCase(case_id="case-1", question="question")],
    )
    repository = FailFirstMarkRepository()
    started = EvaluationRunService(repository).start(
        version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )
    task_service = TaskService(InMemoryTaskRepository())
    dispatcher = EvaluationRunDispatcher(
        repository,
        TaskServiceEvaluationCaseSubmitter(
            TaskSubmissionService(task_service)
        ),
    )

    with pytest.raises(RuntimeError, match="before outbox marking"):
        dispatcher.dispatch_once()
    assert task_service.list(limit=10).total == 1

    assert dispatcher.dispatch_once() == (1, 0)
    assert task_service.list(limit=10).total == 1
    recovered = repository.get_run(started.run.id)
    assert recovered is not None
    assert recovered.case_runs[0].task_id is not None
