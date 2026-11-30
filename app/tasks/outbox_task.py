from celery import Celery, Task
from sqlalchemy.orm import Session, sessionmaker

from app.tasks.outbox import CeleryOutboxPublisher, CelerySender, TaskOutboxDispatcher
from app.tasks.repository import SqlAlchemyTaskRepository


OUTBOX_DISPATCH_TASK_NAME = "app.tasks.outbox.dispatch_pending"


def register_task_outbox_dispatch_task(
    celery_app: Celery,
    session_factory: sessionmaker[Session],
    *,
    interval_seconds: float = 1.0,
    sender: CelerySender | None = None,
) -> Task:
    """Continuously publish committed Task Outbox messages to Celery."""

    @celery_app.task(bind=False, name=OUTBOX_DISPATCH_TASK_NAME)
    def dispatch_pending_task_messages() -> dict[str, int]:
        with session_factory() as session:
            published, failed = TaskOutboxDispatcher(
                SqlAlchemyTaskRepository(session),
                CeleryOutboxPublisher(sender or celery_app),
            ).dispatch_once()
            return {"published": published, "failed": failed}

    beat_schedule = dict(celery_app.conf.beat_schedule or {})
    beat_schedule["dispatch-pending-task-outbox"] = {
        "task": OUTBOX_DISPATCH_TASK_NAME,
        "schedule": interval_seconds,
    }
    celery_app.conf.beat_schedule = beat_schedule
    return dispatch_pending_task_messages


__all__ = [
    "OUTBOX_DISPATCH_TASK_NAME",
    "register_task_outbox_dispatch_task",
]
