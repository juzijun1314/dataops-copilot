from app.tasks.models import TaskCreate
from datetime import datetime

import pytest
from opentelemetry import trace

from app.observability.otel import build_tracer_provider
from app.tasks.execution import TaskSubmissionService
from app.tasks.outbox import (
    CeleryOutboxPublisher,
    OutboxRetryPolicy,
    TaskOutboxDispatcher,
)
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class RecordingPublisher:
    def __init__(self) -> None:
        self.messages = []

    def publish(self, message) -> None:
        self.messages.append(message)


def test_dispatcher_publishes_and_marks_outbox_messages() -> None:
    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="dispatch-me")).task
    publisher = RecordingPublisher()

    count = TaskOutboxDispatcher(repository, publisher).dispatch_once()

    assert count == (1, 0)
    assert [message.task_id for message in publisher.messages] == [task.id]
    assert repository.list_unpublished_outbox() == []


def test_dispatcher_does_not_mark_message_when_publish_fails() -> None:
    repository = InMemoryTaskRepository()
    TaskService(repository).create(TaskCreate(name="retry-me"))

    class FailingPublisher:
        def publish(self, message) -> None:
            raise RuntimeError("broker unavailable")

    dispatcher = TaskOutboxDispatcher(repository, FailingPublisher())

    message_id = repository.list_unpublished_outbox()[0].id

    assert dispatcher.dispatch_once() == (0, 1)

    message = repository.get_outbox(message_id)
    assert message.attempts == 1
    assert message.available_at > message.created_at
    assert message.last_error == "broker unavailable"
    assert message.failed_at is None


def test_dispatcher_dead_letters_message_after_max_attempts() -> None:
    repository = InMemoryTaskRepository()
    TaskService(repository).create(TaskCreate(name="always-fails"))
    message_id = repository.list_unpublished_outbox()[0].id

    class FailingPublisher:
        def publish(self, message) -> None:
            raise RuntimeError("still unavailable")

    dispatcher = TaskOutboxDispatcher(
        repository,
        FailingPublisher(),
        OutboxRetryPolicy(max_attempts=1),
    )

    assert dispatcher.dispatch_once() == (0, 1)

    message = repository.get_outbox(message_id)
    assert message.failed_at is not None
    assert message.attempts == 1
    assert repository.list_unpublished_outbox() == []


def test_one_publish_failure_does_not_block_later_messages() -> None:
    repository = InMemoryTaskRepository()
    first = TaskService(repository).create(TaskCreate(name="first")).task
    second = TaskService(repository).create(TaskCreate(name="second")).task

    class SelectivePublisher:
        def __init__(self) -> None:
            self.published_task_ids = []

        def publish(self, message) -> None:
            if message.task_id == first.id:
                raise RuntimeError("first message failed")
            self.published_task_ids.append(message.task_id)

    publisher = SelectivePublisher()
    result = TaskOutboxDispatcher(repository, publisher).dispatch_once()

    assert result == (1, 1)
    assert publisher.published_task_ids == [second.id]


def test_retry_policy_uses_exponential_backoff_and_cap() -> None:
    policy = OutboxRetryPolicy(
        max_attempts=3,
        base_delay_seconds=5,
        max_delay_seconds=10,
    )
    now = datetime(2026, 1, 1)

    assert (policy.next_available_at(1, now) - now).total_seconds() == 5
    assert (policy.next_available_at(2, now) - now).total_seconds() == 10
    assert (policy.next_available_at(3, now) - now).total_seconds() == 10
    assert policy.exhausted(2) is False
    assert policy.exhausted(3) is True


def test_celery_publisher_routes_execute_command_with_only_task_id() -> None:
    class FakeCelerySender:
        def __init__(self) -> None:
            self.calls = []

        def send_task(self, name, args, queue, headers) -> None:
            self.calls.append((name, args, queue, headers))

    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="celery-task")).task
    message = repository.list_unpublished_outbox()[0].model_copy(
        update={
            "event_type": "task.execute",
            "payload": {"task_id": str(task.id)},
        }
    )
    sender = FakeCelerySender()

    CeleryOutboxPublisher(sender).publish(message)

    assert sender.calls == [
        (
            "app.tasks.worker.execute_task",
            [str(task.id)],
            "task-execution",
            {},
        )
    ]


def test_outbox_persists_and_restores_w3c_trace_context() -> None:
    provider = build_tracer_provider("outbox-propagation-test")
    tracer = provider.get_tracer("outbox-test")
    repository = InMemoryTaskRepository()

    with tracer.start_as_current_span("http.submit") as producer_span:
        submitted = TaskSubmissionService(TaskService(repository)).submit(
            TaskCreate(name="traced-outbox-task")
        )
        expected_trace_id = producer_span.get_span_context().trace_id

    execute_message = next(
        message
        for message in repository.list_unpublished_outbox()
        if message.event_type == "task.execute"
    )
    traceparent = execute_message.payload["_otel_context"]["traceparent"]
    assert traceparent.split("-")[1] == f"{expected_trace_id:032x}"

    class ContextRecordingSender:
        def __init__(self) -> None:
            self.trace_id = 0

        def send_task(self, name, args, queue, headers) -> None:
            self.trace_id = trace.get_current_span().get_span_context().trace_id
            self.headers = headers

    sender = ContextRecordingSender()
    CeleryOutboxPublisher(sender).publish(execute_message)

    assert sender.trace_id == expected_trace_id
    assert sender.headers["traceparent"] == traceparent
    assert trace.get_current_span().get_span_context().is_valid is False
    assert submitted.task.id == execute_message.task_id
    provider.shutdown()


def test_celery_publisher_rejects_unknown_event_type() -> None:
    repository = InMemoryTaskRepository()
    message = repository.list_unpublished_outbox()
    assert message == []

    from datetime import UTC, datetime
    from uuid import uuid4
    from app.tasks.models import TaskOutboxMessage

    invalid = TaskOutboxMessage(
        task_id=uuid4(),
        event_type="task.unknown",
        payload={"task_id": "x"},
        available_at=datetime.now(UTC).replace(tzinfo=None),
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )

    with pytest.raises(ValueError, match="No Celery route"):
        CeleryOutboxPublisher(object()).publish(invalid)
