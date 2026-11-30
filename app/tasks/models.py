from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class TaskStatus(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    RETRYING = "RETRYING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


class TaskAttemptStatus(StrEnum):
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


class TaskCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=100)


class TaskTransition(BaseModel):
    target_status: TaskStatus
    expected_version: int = Field(ge=1)


class TaskApproval(BaseModel):
    approved: bool = True
    reason: str | None = Field(default=None, max_length=1000)


class Task(BaseModel):
    id: UUID
    trace_id: str = Field(min_length=1, max_length=64)
    name: str
    payload: dict[str, Any]
    actor_id: str | None = Field(default=None, min_length=1, max_length=200)
    status: TaskStatus
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    idempotency_key: str | None


class TaskEvent(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    from_status: TaskStatus | None
    to_status: TaskStatus
    version: int = Field(ge=1)
    created_at: datetime


class TaskAttempt(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    attempt_number: int = Field(ge=1)
    status: TaskAttemptStatus
    lease_token: UUID
    started_at: datetime
    heartbeat_at: datetime
    finished_at: datetime | None = None
    last_error: str | None = None


class TaskExecutionClaim(BaseModel):
    task: Task
    attempt: TaskAttempt


class TaskResult(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    thread_id: str = Field(min_length=1)
    final_answer: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    total_tokens: int = Field(default=0, ge=0)
    approval_request: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class TaskRecoveryResult(BaseModel):
    retried: int = Field(default=0, ge=0)
    timed_out: int = Field(default=0, ge=0)


class TaskOutboxMessage(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    event_type: str = Field(min_length=1, max_length=100)
    payload: dict[str, Any]
    attempts: int = Field(default=0, ge=0)
    available_at: datetime
    published_at: datetime | None = None
    failed_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime


class TaskPage(BaseModel):
    items: list[Task]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ErrorDetail(BaseModel):
    code: str
    message: str
