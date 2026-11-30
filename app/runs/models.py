from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.tasks.models import TaskStatus


class AgentRunCreate(BaseModel):
    question: str = Field(min_length=1, max_length=10_000)
    thread_id: str | None = Field(default=None, min_length=1, max_length=200)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=100)


class AgentRunApproval(BaseModel):
    approved: bool = True
    reason: str | None = Field(default=None, max_length=1000)


class AgentRun(BaseModel):
    id: UUID
    status: TaskStatus
    question: str
    trace_id: str
    thread_id: str | None = None
    answer: str | None = None
    total_tokens: int = Field(default=0, ge=0)
    approval_request: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class AgentRunPage(BaseModel):
    items: list[AgentRun]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


__all__ = [
    "AgentRun",
    "AgentRunApproval",
    "AgentRunCreate",
    "AgentRunPage",
]

