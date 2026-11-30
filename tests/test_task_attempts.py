from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.database import Base
from app.tasks.models import TaskAttempt, TaskAttemptStatus, TaskCreate
from app.tasks.repository import InMemoryTaskRepository, SqlAlchemyTaskRepository
from app.tasks.service import TaskService


def create_running_attempt(task_id, attempt_number: int = 1) -> TaskAttempt:
    now = datetime.now(UTC).replace(tzinfo=None)
    return TaskAttempt(
        task_id=task_id,
        attempt_number=attempt_number,
        status=TaskAttemptStatus.RUNNING,
        lease_token=uuid4(),
        started_at=now,
        heartbeat_at=now,
    )


def test_in_memory_repository_stores_attempts_in_number_order() -> None:
    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="attempt-task")).task
    second = create_running_attempt(task.id, attempt_number=2)
    first = create_running_attempt(task.id, attempt_number=1)

    repository.create_attempt(second)
    repository.create_attempt(first)

    assert repository.list_attempts(task.id) == [first, second]


def test_in_memory_repository_rejects_duplicate_attempt_number() -> None:
    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="duplicate-attempt")).task
    repository.create_attempt(create_running_attempt(task.id))

    with pytest.raises(ValueError, match="attempt_number already exists"):
        repository.create_attempt(create_running_attempt(task.id))


def test_sqlalchemy_repository_round_trips_attempt() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        repository = SqlAlchemyTaskRepository(session)
        task = TaskService(repository).create(TaskCreate(name="database-attempt")).task
        attempt = create_running_attempt(task.id)

        repository.create_attempt(attempt)

        assert repository.list_attempts(task.id) == [attempt]
    engine.dispose()


def test_sqlalchemy_repository_enforces_unique_attempt_number() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        repository = SqlAlchemyTaskRepository(session)
        task = TaskService(repository).create(TaskCreate(name="unique-attempt")).task
        repository.create_attempt(create_running_attempt(task.id))

        with pytest.raises(IntegrityError):
            repository.create_attempt(create_running_attempt(task.id))
    engine.dispose()
