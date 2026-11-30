from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db.database import Base
from app.tasks.models import (
    Task,
    TaskEvent,
    TaskOutboxMessage,
    TaskStatus,
)
from app.tasks.repository import SqlAlchemyTaskRepository


def test_task_is_flushed_before_foreign_key_children() -> None:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    task = Task(
        id=uuid4(),
        trace_id=uuid4().hex,
        name="agent.run",
        payload={"query": "diagnose"},
        actor_id="user",
        status=TaskStatus.CREATED,
        version=1,
        created_at=now,
        updated_at=now,
        idempotency_key=None,
    )
    task_event = TaskEvent(
        task_id=task.id,
        from_status=None,
        to_status=TaskStatus.CREATED,
        version=1,
        created_at=now,
    )
    outbox = TaskOutboxMessage(
        task_id=task.id,
        event_type="task.created",
        payload={"task_id": str(task.id)},
        available_at=now,
        created_at=now,
    )

    with Session(engine) as session:
        repository = SqlAlchemyTaskRepository(session)
        repository.create_with_event_and_outbox(task, task_event, outbox)

        assert repository.get(task.id) == task
        assert repository.list_events(task.id) == [task_event]

    engine.dispose()
