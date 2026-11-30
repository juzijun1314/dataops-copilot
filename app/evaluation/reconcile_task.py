import logging

from celery import Celery, Task
from sqlalchemy.orm import Session, sessionmaker

from app.evaluation.reconciler import EvaluationRunReconciler
from app.evaluation.repository import SqlAlchemyEvaluationRunRepository
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService


logger = logging.getLogger(__name__)
RECONCILE_TASK_NAME = "app.evaluation.reconcile_active_runs"


def register_evaluation_reconcile_task(
    celery_app: Celery,
    session_factory: sessionmaker[Session],
    *,
    interval_seconds: float = 2.0,
    batch_size: int = 100,
) -> Task:
    """Periodically converge Run projections from durable Task states."""
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive")
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")

    @celery_app.task(bind=False, name=RECONCILE_TASK_NAME)
    def reconcile_active_runs() -> dict[str, int]:
        run_repository = SqlAlchemyEvaluationRunRepository(session_factory)
        run_ids = run_repository.list_reconcilable_run_ids(limit=batch_size)
        reconciled = 0
        failed = 0
        with session_factory() as session:
            reconciler = EvaluationRunReconciler(
                run_repository,
                TaskService(SqlAlchemyTaskRepository(session)),
            )
            for run_id in run_ids:
                try:
                    reconciler.reconcile(run_id)
                except Exception:
                    failed += 1
                    logger.exception(
                        "Evaluation Run reconciliation failed",
                        extra={
                            "event": "evaluation.run_reconciliation_failed",
                            "evaluation.run_id": str(run_id),
                        },
                    )
                else:
                    reconciled += 1
        return {"scanned": len(run_ids), "reconciled": reconciled, "failed": failed}

    beat_schedule = dict(celery_app.conf.beat_schedule or {})
    beat_schedule["reconcile-active-evaluation-runs"] = {
        "task": RECONCILE_TASK_NAME,
        "schedule": interval_seconds,
    }
    celery_app.conf.beat_schedule = beat_schedule
    return reconcile_active_runs


__all__ = ["RECONCILE_TASK_NAME", "register_evaluation_reconcile_task"]
