from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from typing import Protocol

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.orm_models import TaskRecord
from app.tasks.models import TaskStatus


ACTIVE_RUN_STATUSES = frozenset(
    {
        TaskStatus.CREATED,
        TaskStatus.QUEUED,
        TaskStatus.RUNNING,
        TaskStatus.CANCEL_REQUESTED,
        TaskStatus.RETRYING,
    }
)


class AgentRunCapacityExceededError(Exception):
    def __init__(self, actor_id: str, limit: int) -> None:
        self.actor_id = actor_id
        self.limit = limit
        super().__init__(f"Actor already has {limit} active Agent Runs")


class AgentRunAdmission(Protocol):
    def serialize(self, actor_id: str) -> Iterator[None]: ...

    def ensure_capacity(self, actor_id: str) -> None: ...


class UnlimitedAgentRunAdmission:
    @contextmanager
    def serialize(self, _actor_id: str) -> Iterator[None]:
        yield

    def ensure_capacity(self, _actor_id: str) -> None:
        return None


class SqlAlchemyAgentRunAdmission:
    def __init__(self, session: Session, max_active_runs_per_actor: int) -> None:
        if max_active_runs_per_actor < 1:
            raise ValueError("max_active_runs_per_actor must be at least 1")
        self._session = session
        self._limit = max_active_runs_per_actor

    @contextmanager
    def serialize(self, actor_id: str) -> Iterator[None]:
        if self._session.get_bind().dialect.name != "postgresql":
            yield
            return

        lock_key = _actor_admission_lock_key(actor_id)
        self._session.execute(
            text("SELECT pg_advisory_lock(:lock_key)"),
            {"lock_key": lock_key},
        )
        try:
            yield
        finally:
            self._session.execute(
                text("SELECT pg_advisory_unlock(:lock_key)"),
                {"lock_key": lock_key},
            )

    def ensure_capacity(self, actor_id: str) -> None:
        active_count = int(
            self._session.scalar(
                select(func.count())
                .select_from(TaskRecord)
                .where(
                    TaskRecord.actor_id == actor_id,
                    TaskRecord.name == "agent.run",
                    TaskRecord.status.in_(ACTIVE_RUN_STATUSES),
                )
            )
            or 0
        )
        if active_count >= self._limit:
            raise AgentRunCapacityExceededError(actor_id, self._limit)


def _actor_admission_lock_key(actor_id: str) -> int:
    digest = sha256(f"agent-run-admission\0{actor_id}".encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


__all__ = [
    "ACTIVE_RUN_STATUSES",
    "AgentRunAdmission",
    "AgentRunCapacityExceededError",
    "SqlAlchemyAgentRunAdmission",
    "UnlimitedAgentRunAdmission",
]
