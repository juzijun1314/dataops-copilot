import logging
from datetime import datetime
from typing import Protocol
from uuid import UUID


logger = logging.getLogger(__name__)


class RunningSpanRepository(Protocol):
    def abandon_running_for_attempt(
        self,
        attempt_id: UUID,
        ended_at: datetime,
    ) -> int: ...


class SpanRecoveryService:
    """Reconcile observability state after business recovery confirms lease loss."""

    def __init__(self, repository: RunningSpanRepository) -> None:
        self._repository = repository

    def recover_attempt(self, attempt_id: UUID, recovered_at: datetime) -> int:
        try:
            return self._repository.abandon_running_for_attempt(
                attempt_id,
                recovered_at,
            )
        except Exception:
            logger.exception(
                "Failed to recover abandoned observability spans",
                extra={"attempt_id": str(attempt_id)},
            )
            return 0
