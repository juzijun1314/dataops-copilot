from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.observability.models import SpanRecord, SpanStatus
from app.observability.recovery import SpanRecoveryService
from app.observability.tracing import InMemorySpanRepository
from app.tasks.models import TaskAttemptStatus, TaskCreate, TaskStatus, TaskTransition
from app.tasks.recovery import TaskRecoveryService
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


BASE_TIME = datetime.now(UTC).replace(tzinfo=None)


def claim_task(repository: InMemoryTaskRepository, name: str):
    service = TaskService(repository)
    task = service.create(TaskCreate(name=name)).task
    queued = service.transition(
        task.id,
        TaskTransition(target_status=TaskStatus.QUEUED, expected_version=1),
    )
    for message in repository.list_unpublished_outbox():
        repository.mark_outbox_published(
            message.id,
            BASE_TIME - timedelta(minutes=3),
        )
    claim = repository.claim_for_execution(
        task_id=task.id,
        from_status=TaskStatus.QUEUED,
        expected_version=queued.version,
        lease_token=uuid4(),
        now=BASE_TIME - timedelta(minutes=2),
    )
    assert claim is not None
    return service, task.id, claim


def test_recovery_marks_stale_attempt_timed_out_and_requeues_task() -> None:
    repository = InMemoryTaskRepository()
    service, task_id, claim = claim_task(repository, "recoverable-task")

    result = TaskRecoveryService(
        repository,
        stale_after=timedelta(minutes=1),
        max_attempts=3,
    ).recover_once(BASE_TIME)

    assert result.retried == 1
    assert result.timed_out == 0
    assert service.get(task_id).status is TaskStatus.RETRYING
    assert repository.list_attempts(task_id)[0].status is TaskAttemptStatus.TIMED_OUT
    execute_messages = [
        message
        for message in repository.list_unpublished_outbox()
        if message.event_type == "task.execute"
    ]
    assert len(execute_messages) == 1


def test_recovery_marks_abandoned_running_spans_as_errors() -> None:
    repository = InMemoryTaskRepository()
    _service, _task_id, claim = claim_task(repository, "traced-recovery")
    span_repository = InMemorySpanRepository()
    span_repository.start(
        SpanRecord(
            trace_id="trace-recovery",
            attempt_id=claim.attempt.id,
            span_id="span-running",
            name="tool.execute",
            status=SpanStatus.RUNNING,
            started_at=BASE_TIME - timedelta(minutes=2),
        )
    )

    TaskRecoveryService(
        repository,
        stale_after=timedelta(minutes=1),
        max_attempts=3,
        span_recovery=SpanRecoveryService(span_repository),
    ).recover_once(BASE_TIME)

    [span] = span_repository.spans
    assert span.status is SpanStatus.ERROR
    assert span.ended_at == BASE_TIME
    assert span.duration_ms == 120_000
    assert span.error_type == "WorkerLostError"
    assert span.attributes["recovery.reason"] == "attempt_heartbeat_expired"


def test_recovery_marks_task_timeout_after_max_attempts() -> None:
    repository = InMemoryTaskRepository()
    service, task_id, _claim = claim_task(repository, "exhausted-recovery")

    result = TaskRecoveryService(
        repository,
        stale_after=timedelta(minutes=1),
        max_attempts=1,
    ).recover_once(BASE_TIME)

    assert result.retried == 0
    assert result.timed_out == 1
    assert service.get(task_id).status is TaskStatus.TIMEOUT
    assert repository.list_attempts(task_id)[0].status is TaskAttemptStatus.TIMED_OUT
    assert [
        message
        for message in repository.list_unpublished_outbox()
        if message.event_type == "task.execute"
    ] == []


def test_recovery_confirms_cancellation_when_running_worker_is_lost() -> None:
    repository = InMemoryTaskRepository()
    service, task_id, _claim = claim_task(repository, "cancelled-stale-task")
    requested = service.cancel(task_id)
    assert requested.status is TaskStatus.CANCEL_REQUESTED

    result = TaskRecoveryService(
        repository,
        stale_after=timedelta(minutes=1),
        max_attempts=3,
    ).recover_once(BASE_TIME)

    assert result.retried == 0
    assert result.timed_out == 0
    assert service.get(task_id).status is TaskStatus.CANCELLED
    [attempt] = repository.list_attempts(task_id)
    assert attempt.status is TaskAttemptStatus.CANCELLED


def test_recovery_does_not_reclaim_attempt_that_heartbeated_after_scan() -> None:
    repository = InMemoryTaskRepository()
    service, task_id, claim = claim_task(repository, "heartbeat-race")
    stale_before = BASE_TIME - timedelta(minutes=1)
    stale_candidates = repository.list_stale_attempts(stale_before)
    assert stale_candidates == [claim.attempt]

    assert repository.heartbeat_attempt(
        claim.attempt.id,
        claim.attempt.lease_token,
        BASE_TIME,
    )
    status = repository.recover_stale_attempt(
        attempt_id=claim.attempt.id,
        lease_token=claim.attempt.lease_token,
        stale_before=stale_before,
        max_attempts=3,
        recovered_at=BASE_TIME,
    )

    assert status is None
    assert service.get(task_id).status is TaskStatus.RUNNING
    assert repository.list_attempts(task_id)[0].status is TaskAttemptStatus.RUNNING
