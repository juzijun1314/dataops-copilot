from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class ToolAuditStatus(StrEnum):
    STARTED = "STARTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ToolAuditRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    operation_id: str = Field(min_length=1, max_length=64)
    actor_id: str = Field(min_length=1, max_length=200)
    action: str = Field(min_length=1, max_length=100)
    resource_type: str = Field(min_length=1, max_length=100)
    resource_id: str = Field(min_length=1, max_length=200)
    status: ToolAuditStatus = ToolAuditStatus.STARTED
    trace_id: str | None = Field(default=None, max_length=64)
    started_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )
    finished_at: datetime | None = None
    error_type: str | None = Field(default=None, max_length=200)


class ToolAuditConflictError(Exception):
    pass


class ToolAuditRepository(Protocol):
    def start(self, record: ToolAuditRecord) -> ToolAuditRecord: ...

    def finish(
        self,
        operation_id: str,
        status: ToolAuditStatus,
        *,
        error_type: str | None = None,
    ) -> ToolAuditRecord: ...

    def get(self, operation_id: str) -> ToolAuditRecord | None: ...


class InMemoryToolAuditRepository:
    def __init__(self) -> None:
        self._records: dict[str, ToolAuditRecord] = {}

    def start(self, record: ToolAuditRecord) -> ToolAuditRecord:
        existing = self._records.get(record.operation_id)
        if existing is not None:
            _validate_same_operation(existing, record)
            return existing.model_copy(deep=True)
        self._records[record.operation_id] = record.model_copy(deep=True)
        return record.model_copy(deep=True)

    def finish(
        self,
        operation_id: str,
        status: ToolAuditStatus,
        *,
        error_type: str | None = None,
    ) -> ToolAuditRecord:
        if status is ToolAuditStatus.STARTED:
            raise ValueError("finish requires a terminal audit status")
        existing = self._records.get(operation_id)
        if existing is None:
            raise KeyError(operation_id)
        if existing.status is not ToolAuditStatus.STARTED:
            if existing.status is not status or existing.error_type != error_type:
                raise ToolAuditConflictError(operation_id)
            return existing.model_copy(deep=True)
        updated = existing.model_copy(
            update={
                "status": status,
                "finished_at": datetime.now(UTC).replace(tzinfo=None),
                "error_type": error_type,
            }
        )
        self._records[operation_id] = updated
        return updated.model_copy(deep=True)

    def get(self, operation_id: str) -> ToolAuditRecord | None:
        record = self._records.get(operation_id)
        return None if record is None else record.model_copy(deep=True)


def _validate_same_operation(
    existing: ToolAuditRecord,
    candidate: ToolAuditRecord,
) -> None:
    identity = ("actor_id", "action", "resource_type", "resource_id")
    if any(
        getattr(existing, field) != getattr(candidate, field)
        for field in identity
    ):
        raise ToolAuditConflictError(existing.operation_id)


__all__ = [
    "InMemoryToolAuditRepository",
    "ToolAuditConflictError",
    "ToolAuditRecord",
    "ToolAuditRepository",
    "ToolAuditStatus",
]
