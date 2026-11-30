from celery import Celery

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.tasks.execution import TaskSubmissionService
from app.tasks.models import TaskCreate
from app.tasks.outbox_task import (
    OUTBOX_DISPATCH_TASK_NAME,
    register_task_outbox_dispatch_task,
)
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService


class RecordingSender:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def send_task(self, name, args, queue, headers) -> None:
        self.calls.append(
            {"name": name, "args": args, "queue": queue, "headers": headers}
        )


def test_periodic_task_outbox_dispatch_delivers_committed_messages_once() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        task_service = TaskService(SqlAlchemyTaskRepository(session))
        submitted = TaskSubmissionService(task_service).submit(
            TaskCreate(name="evaluation.case")
        )
    celery_app = Celery(
        "task-outbox-dispatch-test",
        broker="memory://",
        backend="cache+memory://",
    )
    celery_app.conf.task_always_eager = True
    sender = RecordingSender()
    dispatch_task = register_task_outbox_dispatch_task(
        celery_app,
        session_factory,
        interval_seconds=2.0,
        sender=sender,
    )

    first = dispatch_task.apply().get()
    second = dispatch_task.apply().get()

    assert first == {"published": 2, "failed": 0}
    assert second == {"published": 0, "failed": 0}
    assert [call["name"] for call in sender.calls] == [
        "app.tasks.events.handle_task_created",
        "app.tasks.worker.execute_task",
    ]
    assert sender.calls[1]["args"] == [str(submitted.task.id)]
    assert sender.calls[1]["queue"] == "task-execution"
    assert celery_app.tasks[OUTBOX_DISPATCH_TASK_NAME].name == dispatch_task.name
    assert celery_app.conf.beat_schedule["dispatch-pending-task-outbox"] == {
        "task": OUTBOX_DISPATCH_TASK_NAME,
        "schedule": 2.0,
    }
    engine.dispose()
