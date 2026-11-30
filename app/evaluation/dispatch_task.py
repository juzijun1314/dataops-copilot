from celery import Celery, Task
from sqlalchemy.orm import Session, sessionmaker

from app.evaluation.repository import SqlAlchemyEvaluationRunRepository
from app.evaluation.runs import EvaluationRunDispatcher
from app.evaluation.task_submitter import TaskServiceEvaluationCaseSubmitter
from app.tasks.execution import TaskSubmissionService
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService


DISPATCH_TASK_NAME = "app.evaluation.dispatch_pending_cases"


def register_evaluation_dispatch_task(
    celery_app: Celery,
    session_factory: sessionmaker[Session],
    *,
    interval_seconds: float = 5.0,
) -> Task:
    """Register a periodic, idempotent Dispatch Outbox publisher."""

    @celery_app.task(bind=False, name=DISPATCH_TASK_NAME)
    def dispatch_pending_cases() -> dict[str, int]:
        with session_factory() as session:
            task_service = TaskService(SqlAlchemyTaskRepository(session))
            dispatcher = EvaluationRunDispatcher(
                SqlAlchemyEvaluationRunRepository(session_factory),
                TaskServiceEvaluationCaseSubmitter(
                    TaskSubmissionService(task_service)
                ),
            )
            published, failed = dispatcher.dispatch_once()
            return {"published": published, "failed": failed}

    beat_schedule = dict(celery_app.conf.beat_schedule or {})
    beat_schedule["dispatch-pending-evaluation-cases"] = {
        "task": DISPATCH_TASK_NAME,
        "schedule": interval_seconds,
    }
    celery_app.conf.beat_schedule = beat_schedule
    return dispatch_pending_cases


__all__ = ["DISPATCH_TASK_NAME", "register_evaluation_dispatch_task"]
