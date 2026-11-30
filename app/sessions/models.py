from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.tasks.models import TaskStatus


class ConversationSessionCreate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)


class ConversationSession(BaseModel):
    id: UUID
    actor_id: str
    title: str | None = None
    created_at: datetime
    updated_at: datetime


class ConversationSessionPage(BaseModel):
    items: list[ConversationSession]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class SessionMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=10_000)
    idempotency_key: str = Field(min_length=1, max_length=50)


class ConversationMessage(BaseModel):
    id: UUID
    session_id: UUID
    content: str
    idempotency_key: str
    run_id: UUID | None = None
    created_at: datetime


class ConversationMessagePage(BaseModel):
    items: list[ConversationMessage]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ConversationTurn(BaseModel):
    message_id: UUID
    content: str
    run_id: UUID | None = None
    run_status: TaskStatus | None = None
    trace_id: str | None = None
    answer: str | None = None
    total_tokens: int = Field(default=0, ge=0)
    approval_request: dict[str, object] | None = None
    created_at: datetime


class ConversationTimelinePage(BaseModel):
    items: list[ConversationTurn]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


__all__ = [
    "ConversationMessage",
    "ConversationMessagePage",
    "ConversationSession",
    "ConversationSessionCreate",
    "ConversationSessionPage",
    "ConversationTimelinePage",
    "ConversationTurn",
    "SessionMessageCreate",
]

