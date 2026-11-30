from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunRepository,
    EvaluationRunStatus,
    StartedEvaluationRun,
)
from app.tasks.models import Task, TaskStatus


class TaskReader(Protocol):
    def get(self, task_id: UUID) -> Task: ...


class EvaluationRunReconciler:
    """Rebuild stored Run progress from durable Task state."""

    def __init__(
        self,
        run_repository: EvaluationRunRepository,
        task_reader: TaskReader,
    ) -> None:
        self._run_repository = run_repository
        self._task_reader = task_reader

    def reconcile(self, run_id: UUID) -> StartedEvaluationRun:
        started = self._run_repository.get_run(run_id)
        if started is None:
            raise ValueError(f"evaluation run was not found: {run_id}")

        case_statuses = {
            case_run.id: (
                EvaluationCaseRunStatus.PENDING
                if case_run.task_id is None
                else _case_status(self._task_reader.get(case_run.task_id).status)
            )
            for case_run in started.case_runs
        }
        run_status = _run_status(list(case_statuses.values()))
        finished_at = (
            datetime.now(UTC).replace(tzinfo=None)
            if run_status
            in {
                EvaluationRunStatus.COMPLETED,
                EvaluationRunStatus.COMPLETED_WITH_ERRORS,
                EvaluationRunStatus.CANCELLED,
            }
            else None
        )
        self._run_repository.update_status_projection(
            run_id,
            case_statuses,
            run_status,
            finished_at,
        )
        reconciled = self._run_repository.get_run(run_id)
        if reconciled is None:  # Defensive: the update must not delete the Run.
            raise RuntimeError("evaluation run disappeared during reconciliation")
        return reconciled


def _case_status(task_status: TaskStatus) -> EvaluationCaseRunStatus:
    return {
        TaskStatus.CREATED: EvaluationCaseRunStatus.PENDING,
        TaskStatus.QUEUED: EvaluationCaseRunStatus.QUEUED,
        TaskStatus.RUNNING: EvaluationCaseRunStatus.RUNNING,
        TaskStatus.CANCEL_REQUESTED: EvaluationCaseRunStatus.RUNNING,
        TaskStatus.RETRYING: EvaluationCaseRunStatus.RETRYING,
        TaskStatus.WAITING_APPROVAL: EvaluationCaseRunStatus.RUNNING,
        TaskStatus.SUCCESS: EvaluationCaseRunStatus.COMPLETED,
        TaskStatus.FAILED: EvaluationCaseRunStatus.ERROR,
        TaskStatus.TIMEOUT: EvaluationCaseRunStatus.ERROR,
        TaskStatus.CANCELLED: EvaluationCaseRunStatus.CANCELLED,
    }[task_status]


def _run_status(
    case_statuses: list[EvaluationCaseRunStatus],
) -> EvaluationRunStatus:
    if not case_statuses:
        raise ValueError("evaluation run must contain at least one case")
    if all(status is EvaluationCaseRunStatus.CANCELLED for status in case_statuses):
        return EvaluationRunStatus.CANCELLED
    terminal = {
        EvaluationCaseRunStatus.COMPLETED,
        EvaluationCaseRunStatus.ERROR,
        EvaluationCaseRunStatus.CANCELLED,
    }
    if all(status in terminal for status in case_statuses):
        if all(
            status is EvaluationCaseRunStatus.COMPLETED
            for status in case_statuses
        ):
            return EvaluationRunStatus.COMPLETED
        return EvaluationRunStatus.COMPLETED_WITH_ERRORS
    if all(
        status
        in {
            EvaluationCaseRunStatus.PENDING,
            EvaluationCaseRunStatus.QUEUED,
        }
        for status in case_statuses
    ):
        return EvaluationRunStatus.QUEUED
    return EvaluationRunStatus.RUNNING


__all__ = ["EvaluationRunReconciler", "TaskReader"]
