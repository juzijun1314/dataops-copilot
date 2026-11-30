from uuid import uuid4

from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.task_submitter import TaskServiceEvaluationCaseSubmitter
from app.tasks.execution import TaskSubmissionService
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


def test_case_submitter_creates_a_queued_idempotent_task() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    submitter = TaskServiceEvaluationCaseSubmitter(
        TaskSubmissionService(task_service)
    )
    run_id = uuid4()
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=1,
        cases=[AgentEvaluationCase(case_id="case-1", question="question")],
    )

    first_task_id = submitter.submit(
        run_id=run_id,
        dataset_id=version.dataset_id,
        dataset_version_id=version.id,
        dataset_version_number=version.version_number,
        case_key=version.cases[0].case_id,
    )
    duplicate_task_id = submitter.submit(
        run_id=run_id,
        dataset_id=version.dataset_id,
        dataset_version_id=version.id,
        dataset_version_number=version.version_number,
        case_key=version.cases[0].case_id,
    )
    task = task_service.get(first_task_id)

    assert duplicate_task_id == first_task_id
    assert task.name == "evaluation.case"
    assert task.payload["evaluation_run_id"] == str(run_id)
    assert task.payload["case_key"] == "case-1"
    assert "query" not in task.payload
