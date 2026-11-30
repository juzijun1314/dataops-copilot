from datetime import UTC, datetime
from uuid import uuid4

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base, TaskAttemptRecord, TaskRecord
from app.observability.models import SpanRecord, SpanStatus
from app.observability.repository import SqlAlchemySpanRepository
from app.tasks.models import TaskAttemptStatus, TaskStatus


def test_sqlalchemy_span_repository_inserts_running_then_updates_finished() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    task_id = uuid4()
    attempt_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory.begin() as session:
        session.add(
            TaskRecord(
                id=task_id,
                trace_id="trace-123",
                name="traced-task",
                payload={},
                idempotency_key=None,
                status=TaskStatus.RUNNING,
                version=3,
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            TaskAttemptRecord(
                id=attempt_id,
                task_id=task_id,
                attempt_number=1,
                status=TaskAttemptStatus.RUNNING,
                lease_token=uuid4(),
                started_at=now,
                heartbeat_at=now,
            )
        )

    repository = SqlAlchemySpanRepository(session_factory)
    running = SpanRecord(
        span_id="span-123",
        trace_id="trace-123",
        attempt_id=attempt_id,
        name="llm.request",
        status=SpanStatus.RUNNING,
        started_at=now,
        attributes={"llm.model": "test-model"},
    )
    repository.start(running)

    assert repository.list_by_trace("trace-123") == [running]

    finished = running.model_copy(
        update={
            "status": SpanStatus.SUCCESS,
            "ended_at": now,
            "duration_ms": 12.5,
            "attributes": {
                "llm.model": "test-model",
                "llm.total_tokens": 10,
            },
        }
    )
    repository.finish(finished)

    assert repository.list_by_trace("trace-123") == [finished]
    engine.dispose()


def test_sqlalchemy_span_repository_abandons_only_running_attempt_spans() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    task_id = uuid4()
    attempt_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory.begin() as session:
        session.add(
            TaskRecord(
                id=task_id,
                trace_id="trace-abandoned",
                name="abandoned-task",
                payload={},
                idempotency_key=None,
                status=TaskStatus.RUNNING,
                version=3,
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            TaskAttemptRecord(
                id=attempt_id,
                task_id=task_id,
                attempt_number=1,
                status=TaskAttemptStatus.TIMED_OUT,
                lease_token=uuid4(),
                started_at=now,
                heartbeat_at=now,
                finished_at=now,
            )
        )

    repository = SqlAlchemySpanRepository(session_factory)
    started_at = now.replace(microsecond=0)
    running = SpanRecord(
        span_id="span-abandoned",
        trace_id="trace-abandoned",
        attempt_id=attempt_id,
        name="llm.request",
        status=SpanStatus.RUNNING,
        started_at=started_at,
    )
    repository.start(running)
    recovered_at = started_at.replace(second=(started_at.second + 1) % 60)
    if recovered_at <= started_at:
        from datetime import timedelta

        recovered_at = started_at + timedelta(seconds=1)

    assert repository.abandon_running_for_attempt(attempt_id, recovered_at) == 1
    assert repository.abandon_running_for_attempt(attempt_id, recovered_at) == 0

    [span] = repository.list_by_trace("trace-abandoned")
    assert span.status is SpanStatus.ERROR
    assert span.ended_at == recovered_at
    assert span.duration_ms == 1000
    assert span.error_type == "WorkerLostError"
    engine.dispose()
