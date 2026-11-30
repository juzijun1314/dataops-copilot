from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.tasks.models import TaskRecoveryResult, TaskStatus
from app.tasks.repository import TaskRepository


class AttemptSpanRecovery(Protocol):
    def recover_attempt(self, attempt_id: UUID, recovered_at: datetime) -> int: ...


class TaskRecoveryService:
    def __init__(
        self,
        repository: TaskRepository,
        stale_after: timedelta = timedelta(minutes=1),
        max_attempts: int = 3,
        span_recovery: AttemptSpanRecovery | None = None,
    ) -> None:
        if stale_after <= timedelta(0):
            raise ValueError("stale_after must be positive")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._repository = repository
        self._stale_after = stale_after
        self._max_attempts = max_attempts
        self._span_recovery = span_recovery

    def recover_once(self, now: datetime | None = None) -> TaskRecoveryResult:
        recovered_at = now or datetime.now(UTC).replace(tzinfo=None)
        stale_before = recovered_at - self._stale_after
        retried = 0
        timed_out = 0
        for attempt in self._repository.list_stale_attempts(stale_before):
            status = self._repository.recover_stale_attempt(
                attempt_id=attempt.id,
                lease_token=attempt.lease_token,
                stale_before=stale_before,
                max_attempts=self._max_attempts,
                recovered_at=recovered_at,
            )
            if status is not None and self._span_recovery is not None:
                self._span_recovery.recover_attempt(attempt.id, recovered_at)
            if status is TaskStatus.RETRYING:
                retried += 1
            elif status is TaskStatus.TIMEOUT:
                timed_out += 1
        return TaskRecoveryResult(retried=retried, timed_out=timed_out)
