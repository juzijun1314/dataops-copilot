from uuid import UUID

from app.tasks.execution import TaskSubmissionService
from app.tasks.models import TaskCreate


class TaskServiceEvaluationCaseSubmitter:
    """Create one durable Task for each Case while leaving concurrency to Celery."""

    def __init__(self, task_submission_service: TaskSubmissionService) -> None:
        self._task_submission_service = task_submission_service

    def submit(
        self,
        *,
        run_id: UUID,
        dataset_id: UUID,
        dataset_version_id: UUID,
        dataset_version_number: int,
        case_key: str,
    ) -> UUID:
        result = self._task_submission_service.submit(
            TaskCreate(
                name="evaluation.case",
                payload={
                    "evaluation_run_id": str(run_id),
                    "dataset_id": str(dataset_id),
                    "dataset_version_id": str(dataset_version_id),
                    "dataset_version_number": dataset_version_number,
                    "case_key": case_key,
                },
                idempotency_key=f"evaluation:{run_id}:{case_key}",
            )
        )
        return result.task.id


__all__ = ["TaskServiceEvaluationCaseSubmitter"]
