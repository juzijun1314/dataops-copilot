from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TraceContext(BaseModel):
    """Immutable identifiers propagated through one task execution attempt."""

    model_config = ConfigDict(frozen=True)

    trace_id: str = Field(min_length=1, max_length=64)
    attempt_id: UUID
    parent_span_id: str | None = None


class SpanStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"


class SpanRecord(BaseModel):
    trace_id: str = Field(min_length=1, max_length=64)
    attempt_id: UUID
    span_id: str = Field(min_length=1, max_length=64)
    parent_span_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    status: SpanStatus
    started_at: datetime
    ended_at: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    error_type: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def validate_lifecycle(self) -> "SpanRecord":
        if self.status is SpanStatus.RUNNING:
            if self.ended_at is not None or self.duration_ms is not None:
                raise ValueError("running spans must not have end time or duration")
        elif self.ended_at is None or self.duration_ms is None:
            raise ValueError("finished spans require end time and duration")
        return self


class TraceDetail(BaseModel):
    trace_id: str = Field(min_length=1, max_length=64)
    spans: list[SpanRecord]


class TraceSpanNode(BaseModel):
    span: SpanRecord
    children: list["TraceSpanNode"] = Field(default_factory=list)
    orphaned: bool = False


class TraceTreeDetail(BaseModel):
    trace_id: str = Field(min_length=1, max_length=64)
    roots: list[TraceSpanNode]
