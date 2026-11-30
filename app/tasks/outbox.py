from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.observability.propagation import (
    propagation_headers,
    restore_trace_context,
)
from app.tasks.models import TaskOutboxMessage


class CelerySender(Protocol):
    def send_task(
        self,
        name: str,
        args: list[str],
        queue: str,
        headers: dict[str, str],
    ) -> None: ...


class CeleryOutboxPublisher:
    """Adapter around Celery's send_task without coupling the domain to Celery."""

    _ROUTES = {
        "task.created": ("app.tasks.events.handle_task_created", "task-events"),
        "task.execute": ("app.tasks.worker.execute_task", "task-execution"),
    }

    def __init__(self, sender: CelerySender) -> None:
        self._sender = sender

    def publish(self, message: TaskOutboxMessage) -> None:
        route = self._ROUTES.get(message.event_type)
        if route is None:
            raise ValueError(
                f"No Celery route configured for {message.event_type}"
            )

        task_id = message.payload.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task.execute payload must contain a task_id")

        task_name, queue = route
        with restore_trace_context(message.payload):
            self._sender.send_task(
                name=task_name,
                args=[task_id],
                queue=queue,
                headers=propagation_headers(message.payload),
            )


class OutboxRepository(Protocol):
    def list_unpublished_outbox(self) -> list[TaskOutboxMessage]: ...

    def mark_outbox_published(
        self,
        message_id: UUID,
        published_at: datetime,
    ) -> None: ...

    def mark_outbox_failed(
        self,
        message_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
        failed_at: datetime | None,
    ) -> None: ...


class OutboxPublisher(Protocol):
    def publish(self, message: TaskOutboxMessage) -> None: ...


class OutboxRetryPolicy:
    def __init__(
        self,
        max_attempts: int = 5,
        base_delay_seconds: int = 5,
        max_delay_seconds: int = 300,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if base_delay_seconds < 1:
            raise ValueError("base_delay_seconds must be at least 1")
        if max_delay_seconds < base_delay_seconds:
            raise ValueError(
                "max_delay_seconds must be greater than or equal to base delay"
            )
        self._max_attempts = max_attempts
        self._base_delay_seconds = base_delay_seconds
        self._max_delay_seconds = max_delay_seconds

    def next_available_at(self, attempts: int, now: datetime) -> datetime:
        delay_seconds = min(
            self._base_delay_seconds * (2 ** max(attempts - 1, 0)),
            self._max_delay_seconds,
        )
        return now + timedelta(seconds=delay_seconds)

    def exhausted(self, attempts: int) -> bool:
        return attempts >= self._max_attempts


class TaskOutboxDispatcher:
    def __init__(
        self,
        repository: OutboxRepository,
        publisher: OutboxPublisher,
        retry_policy: OutboxRetryPolicy | None = None,
    ) -> None:
        self._repository = repository
        self._publisher = publisher
        self._retry_policy = retry_policy or OutboxRetryPolicy()

    def dispatch_once(self) -> tuple[int, int]:
        published_count = 0
        failed_count = 0
        for message in self._repository.list_unpublished_outbox():
            try:
                self._publisher.publish(message)
            except Exception as exc:
                failed_count += 1
                attempts = message.attempts + 1
                now = datetime.now(UTC).replace(tzinfo=None)
                exhausted = self._retry_policy.exhausted(attempts)
                self._repository.mark_outbox_failed(
                    message.id,
                    attempts,
                    self._retry_policy.next_available_at(attempts, now),
                    str(exc),
                    now if exhausted else None,
                )
                continue

            self._repository.mark_outbox_published(
                message.id,
                datetime.now(UTC).replace(tzinfo=None),
            )
            published_count += 1
        return published_count, failed_count
