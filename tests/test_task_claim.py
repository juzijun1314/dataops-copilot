from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.tasks.models import (
    TaskAttemptStatus,
    TaskCreate,
    TaskStatus,
    TaskTransition,
)
from app.tasks.repository import InMemoryTaskRepository, SqlAlchemyTaskRepository
from app.tasks.service import TaskService


def test_only_one_worker_can_claim_a_task_version() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    task = service.create(TaskCreate(name="claim-task")).task
    queued = service.transition(
        task.id,
        command=TaskTransition(
            target_status=TaskStatus.QUEUED,
            expected_version=task.version,
        ),
    )

    first = repository.claim_for_execution(
        task_id=task.id,
        from_status=TaskStatus.QUEUED,
        expected_version=queued.version,
        lease_token=uuid4(),
        now=datetime.now(UTC).replace(tzinfo=None),
    )
    second = repository.claim_for_execution(
        task_id=task.id,
        from_status=TaskStatus.QUEUED,
        expected_version=queued.version,
        lease_token=uuid4(),
        now=datetime.now(UTC).replace(tzinfo=None),
    )

    assert first is not None
    assert first.task.status is TaskStatus.RUNNING
    assert first.attempt.attempt_number == 1
    assert second is None
    assert len(repository.list_attempts(task.id)) == 1


def test_wrong_lease_cannot_finish_attempt_or_task() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    task = service.create(TaskCreate(name="lease-task")).task
    queued = service.transition(
        task.id,
        TaskTransition(
            target_status=TaskStatus.QUEUED,
            expected_version=task.version,
        ),
    )
    claim = repository.claim_for_execution(
        task_id=task.id,
        from_status=TaskStatus.QUEUED,
        expected_version=queued.version,
        lease_token=uuid4(),
        now=datetime.now(UTC).replace(tzinfo=None),
    )
    assert claim is not None

    did_finish = repository.finish_execution(
        task_id=task.id,
        expected_task_version=claim.task.version,
        attempt_id=claim.attempt.id,
        lease_token=uuid4(),
        attempt_status=TaskAttemptStatus.SUCCESS,
        target_task_status=TaskStatus.SUCCESS,
        finished_at=datetime.now(UTC).replace(tzinfo=None),
    )

    assert did_finish is False
    assert repository.get(task.id).status is TaskStatus.RUNNING
    assert repository.list_attempts(task.id)[0].status is TaskAttemptStatus.RUNNING


def test_sqlalchemy_wrong_lease_rolls_back_task_and_attempt() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        repository = SqlAlchemyTaskRepository(session)
        service = TaskService(repository)
        task = service.create(TaskCreate(name="database-lease-task")).task
        queued = service.transition(
            task.id,
            TaskTransition(
                target_status=TaskStatus.QUEUED,
                expected_version=task.version,
            ),
        )
        claim = repository.claim_for_execution(
            task_id=task.id,
            from_status=TaskStatus.QUEUED,
            expected_version=queued.version,
            lease_token=uuid4(),
            now=datetime.now(UTC).replace(tzinfo=None),
        )
        assert claim is not None

        did_finish = repository.finish_execution(
            task_id=task.id,
            expected_task_version=claim.task.version,
            attempt_id=claim.attempt.id,
            lease_token=uuid4(),
            attempt_status=TaskAttemptStatus.SUCCESS,
            target_task_status=TaskStatus.SUCCESS,
            finished_at=datetime.now(UTC).replace(tzinfo=None),
        )

        assert did_finish is False
        assert repository.get(task.id).status is TaskStatus.RUNNING
        assert repository.list_attempts(task.id)[0].status is (
            TaskAttemptStatus.RUNNING
        )
    engine.dispose()


def test_sqlalchemy_worker_observes_cancellation_from_another_session(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'cancel.db'}")
    Base.metadata.create_all(engine)
    with (
        Session(engine, expire_on_commit=False) as worker_session,
        Session(engine, expire_on_commit=False) as api_session,
    ):
        worker_service = TaskService(SqlAlchemyTaskRepository(worker_session))
        task = worker_service.create(TaskCreate(name="cross-session-cancel")).task
        queued = worker_service.transition(
            task.id,
            TaskTransition(
                target_status=TaskStatus.QUEUED,
                expected_version=task.version,
            ),
        )
        claim = worker_service.claim_for_execution(
            task.id,
            queued.version,
            uuid4(),
        )
        assert claim is not None
        assert worker_service.get(task.id).status is TaskStatus.RUNNING

        api_service = TaskService(SqlAlchemyTaskRepository(api_session))
        requested = api_service.cancel(task.id)
        assert requested.status is TaskStatus.CANCEL_REQUESTED

        assert worker_service.get(task.id).status is TaskStatus.CANCEL_REQUESTED
        cancelled = worker_service.confirm_cancellation(
            task.id,
            claim.attempt.id,
            claim.attempt.lease_token,
        )
        assert cancelled.status is TaskStatus.CANCELLED

    engine.dispose()


def test_heartbeat_requires_current_running_lease() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    task = service.create(TaskCreate(name="heartbeat-task")).task
    queued = service.transition(
        task.id,
        TaskTransition(
            target_status=TaskStatus.QUEUED,
            expected_version=task.version,
        ),
    )
    claim = repository.claim_for_execution(
        task_id=task.id,
        from_status=TaskStatus.QUEUED,
        expected_version=queued.version,
        lease_token=uuid4(),
        now=datetime(2026, 11, 2, 10, 0),
    )
    assert claim is not None
    next_heartbeat = datetime(2026, 11, 2, 10, 1)

    assert repository.heartbeat_attempt(
        claim.attempt.id,
        uuid4(),
        next_heartbeat,
    ) is False
    assert repository.heartbeat_attempt(
        claim.attempt.id,
        claim.attempt.lease_token,
        next_heartbeat,
    ) is True
    assert repository.list_attempts(task.id)[0].heartbeat_at == next_heartbeat

    assert repository.finish_execution(
        task_id=task.id,
        expected_task_version=claim.task.version,
        attempt_id=claim.attempt.id,
        lease_token=claim.attempt.lease_token,
        attempt_status=TaskAttemptStatus.SUCCESS,
        target_task_status=TaskStatus.SUCCESS,
        finished_at=datetime(2026, 11, 2, 10, 2),
    ) is True
    assert repository.heartbeat_attempt(
        claim.attempt.id,
        claim.attempt.lease_token,
        datetime(2026, 11, 2, 10, 3),
    ) is False
