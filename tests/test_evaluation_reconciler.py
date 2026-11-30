from uuid import UUID, uuid4

from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.reconciler import EvaluationRunReconciler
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
from app.tasks.models import Task, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class MutableTaskReader:
    def __init__(self, task_service: TaskService) -> None:
        self._task_service = task_service
        self.statuses: dict[UUID, TaskStatus] = {}

    def get(self, task_id: UUID) -> Task:
        task = self._task_service.get(task_id)
        return task.model_copy(update={"status": self.statuses[task_id]})


def test_reconciler_projects_retry_and_completion_without_using_passed() -> None:
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=1,
        cases=[
            AgentEvaluationCase(case_id="case-1", question="question 1"),
            AgentEvaluationCase(case_id="case-2", question="question 2"),
        ],
    )
    repository = InMemoryEvaluationRunRepository()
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
    EvaluationRunDispatcher(
        repository,
        TaskServiceEvaluationCaseSubmitter(TaskSubmissionService(task_service)),
    ).dispatch_once()
    dispatched = repository.get_run(started.run.id)
    assert dispatched is not None
    task_ids = [item.task_id for item in dispatched.case_runs]
    assert all(task_id is not None for task_id in task_ids)
    concrete_task_ids = [task_id for task_id in task_ids if task_id is not None]
    reader = MutableTaskReader(task_service)
    reconciler = EvaluationRunReconciler(repository, reader)

    reader.statuses = {
        concrete_task_ids[0]: TaskStatus.RUNNING,
        concrete_task_ids[1]: TaskStatus.RETRYING,
    }
    active = reconciler.reconcile(started.run.id)

    assert active.run.status is EvaluationRunStatus.RUNNING
    assert active.run.finished_at is None
    assert [item.status for item in active.case_runs] == [
        EvaluationCaseRunStatus.RUNNING,
        EvaluationCaseRunStatus.RETRYING,
    ]

    # Whether either EvaluationCaseResult passed is deliberately not an input.
    reader.statuses = {
        concrete_task_ids[0]: TaskStatus.SUCCESS,
        concrete_task_ids[1]: TaskStatus.SUCCESS,
    }
    completed = reconciler.reconcile(started.run.id)

    assert completed.run.status is EvaluationRunStatus.COMPLETED
    assert completed.run.finished_at is not None
    assert all(
        item.status is EvaluationCaseRunStatus.COMPLETED
        for item in completed.case_runs
    )


def test_reconciler_marks_run_completed_with_errors_for_failed_task() -> None:
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=1,
        cases=[AgentEvaluationCase(case_id="case-1", question="question")],
    )
    repository = InMemoryEvaluationRunRepository()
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
    EvaluationRunDispatcher(
        repository,
        TaskServiceEvaluationCaseSubmitter(TaskSubmissionService(task_service)),
    ).dispatch_once()
    dispatched = repository.get_run(started.run.id)
    assert dispatched is not None
    task_id = dispatched.case_runs[0].task_id
    assert task_id is not None
    reader = MutableTaskReader(task_service)
    reader.statuses = {task_id: TaskStatus.FAILED}

    result = EvaluationRunReconciler(repository, reader).reconcile(started.run.id)

    assert result.case_runs[0].status is EvaluationCaseRunStatus.ERROR
    assert result.run.status is EvaluationRunStatus.COMPLETED_WITH_ERRORS
    assert result.run.finished_at is not None
