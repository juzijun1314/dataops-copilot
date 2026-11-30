from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base
from app.tasks.models import TaskAttemptStatus, TaskStatus
from app.observability.models import SpanStatus
from app.evaluation.runs import EvaluationCaseRunStatus, EvaluationRunStatus
from app.security.audit import ToolAuditStatus


EMBEDDING_DIMENSIONS = 3


class ConversationSessionRecord(Base):
    __tablename__ = "conversation_sessions"
    __table_args__ = (
        Index(
            "ix_conversation_sessions_actor_updated",
            "actor_id",
            "updated_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class ConversationMessageRecord(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "idempotency_key",
            name="uq_conversation_messages_session_idempotency",
        ),
        UniqueConstraint(
            "run_id",
            name="uq_conversation_messages_run_id",
        ),
        Index(
            "ix_conversation_messages_session_created",
            "session_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversation_sessions.id"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text(), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(50), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class TaskRecord(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_tasks_version"),
        Index("ix_tasks_status_created_at", "status", "created_at"),
        Index(
            "ix_tasks_actor_name_status_created",
            "actor_id",
            "name",
            "status",
            "created_at",
        ),
        Index(
            "ix_tasks_actor_name_created",
            "actor_id",
            "name",
            "created_at",
        ),
        Index("ix_tasks_idempotency_key", "idempotency_key", unique=True),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, name="task_status", native_enum=False, length=20),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class ToolAuditRecordRow(Base):
    __tablename__ = "tool_audit_records"
    __table_args__ = (
        Index("ix_tool_audit_actor_started", "actor_id", "started_at"),
        Index("ix_tool_audit_resource_started", "resource_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    operation_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[ToolAuditStatus] = mapped_column(
        Enum(
            ToolAuditStatus,
            name="tool_audit_status",
            native_enum=False,
            length=20,
        ),
        nullable=False,
    )
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(), nullable=True
    )
    error_type: Mapped[str | None] = mapped_column(String(200), nullable=True)


class TaskEventRecord(Base):
    __tablename__ = "task_events"
    __table_args__ = (
        Index("ix_task_events_task_id_created_at", "task_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
    )
    from_status: Mapped[TaskStatus | None] = mapped_column(
        Enum(TaskStatus, name="task_status", native_enum=False, length=20),
        nullable=True,
    )
    to_status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, name="task_status", native_enum=False, length=20),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class TaskAttemptRecord(Base):
    __tablename__ = "task_attempts"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "attempt_number",
            name="uq_task_attempts_task_id_attempt_number",
        ),
        Index("ix_task_attempts_task_id_started_at", "task_id", "started_at"),
        Index("ix_task_attempts_status_heartbeat_at", "status", "heartbeat_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
    )
    attempt_number: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[TaskAttemptStatus] = mapped_column(
        Enum(TaskAttemptStatus, name="task_attempt_status", native_enum=False),
        nullable=False,
    )
    lease_token: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text(), nullable=True)


class TraceSpanRecord(Base):
    __tablename__ = "trace_spans"
    __table_args__ = (
        Index("ix_trace_spans_trace_id_started_at", "trace_id", "started_at"),
        Index(
            "ix_trace_spans_attempt_id_started_at",
            "attempt_id",
            "started_at",
        ),
        Index("ix_trace_spans_parent_span_id", "parent_span_id"),
        Index("ix_trace_spans_name_started_at", "name", "started_at"),
        Index("ix_trace_spans_status_started_at", "status", "started_at"),
    )

    span_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("task_attempts.id"),
        nullable=False,
    )
    parent_span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[SpanStatus] = mapped_column(
        Enum(SpanStatus, name="trace_span_status", native_enum=False, length=20),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float(), nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text(), nullable=True)


class TaskResultRecord(Base):
    __tablename__ = "task_results"
    __table_args__ = (
        Index("ix_task_results_task_id", "task_id", unique=True),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
    )
    thread_id: Mapped[str] = mapped_column(String(200), nullable=False)
    final_answer: Mapped[str | None] = mapped_column(Text(), nullable=True)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    trace: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    total_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    approval_request: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class TaskOutboxRecord(Base):
    __tablename__ = "task_outbox"
    __table_args__ = (
        Index("ix_task_outbox_unpublished_available", "published_at", "available_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class KnowledgeChunkRecord(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index(
            "ix_knowledge_chunks_document_id_position",
            "document_id",
            "position",
        ),
    )

    chunk_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(200), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text(), nullable=False)
    start_character: Mapped[int] = mapped_column(nullable=False)
    end_character: Mapped[int] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(String(1000), nullable=False)
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
    )
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(), "sqlite"),
        nullable=False,
    )


class KnowledgeDocumentRecord(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (Index("ix_knowledge_documents_source", "source"),)

    document_id: Mapped[str] = mapped_column(String(180), primary_key=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    raw_content: Mapped[str] = mapped_column(Text(), nullable=False)
    source: Mapped[str] = mapped_column(String(1000), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    chunk_size: Mapped[int] = mapped_column(nullable=False)
    chunk_overlap: Mapped[int] = mapped_column(nullable=False)
    document_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class EvaluationDatasetRecord(Base):
    __tablename__ = "evaluation_datasets"
    __table_args__ = (
        UniqueConstraint("name", name="uq_evaluation_datasets_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class EvaluationDatasetVersionRecord(Base):
    __tablename__ = "evaluation_dataset_versions"
    __table_args__ = (
        UniqueConstraint(
            "dataset_id",
            "version_number",
            name="uq_evaluation_dataset_versions_dataset_version",
        ),
        CheckConstraint(
            "version_number >= 1",
            name="ck_evaluation_dataset_versions_number",
        ),
        Index(
            "ix_evaluation_dataset_versions_dataset_created",
            "dataset_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_datasets.id"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class EvaluationCaseRecord(Base):
    __tablename__ = "evaluation_cases"
    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "case_key",
            name="uq_evaluation_cases_version_case_key",
        ),
        UniqueConstraint(
            "version_id",
            "position",
            name="uq_evaluation_cases_version_position",
        ),
        CheckConstraint(
            "position >= 0",
            name="ck_evaluation_cases_position",
        ),
        Index(
            "ix_evaluation_cases_version_position",
            "version_id",
            "position",
        ),
        Index("ix_evaluation_cases_case_key", "case_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_dataset_versions.id"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(nullable=False)
    case_key: Mapped[str] = mapped_column(String(100), nullable=False)
    question: Mapped[str] = mapped_column(Text(), nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class EvaluationRunRecord(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        Index(
            "ix_evaluation_runs_dataset_version_created",
            "dataset_version_id",
            "created_at",
        ),
        Index("ix_evaluation_runs_status_created", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_datasets.id"),
        nullable=False,
    )
    dataset_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_dataset_versions.id"),
        nullable=False,
    )
    dataset_version_number: Mapped[int] = mapped_column(nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[EvaluationRunStatus] = mapped_column(
        Enum(
            EvaluationRunStatus,
            name="evaluation_run_status",
            native_enum=False,
            length=30,
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)


class EvaluationCaseRunRecord(Base):
    __tablename__ = "evaluation_case_runs"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "case_key",
            name="uq_evaluation_case_runs_run_case_key",
        ),
        UniqueConstraint(
            "run_id",
            "position",
            name="uq_evaluation_case_runs_run_position",
        ),
        UniqueConstraint(
            "task_id",
            name="uq_evaluation_case_runs_task_id",
        ),
        CheckConstraint(
            "position >= 0",
            name="ck_evaluation_case_runs_position",
        ),
        Index(
            "ix_evaluation_case_runs_run_position",
            "run_id",
            "position",
        ),
        Index(
            "ix_evaluation_case_runs_status",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_runs.id"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(nullable=False)
    case_key: Mapped[str] = mapped_column(String(100), nullable=False)
    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=True,
    )
    status: Mapped[EvaluationCaseRunStatus] = mapped_column(
        Enum(
            EvaluationCaseRunStatus,
            name="evaluation_case_run_status",
            native_enum=False,
            length=20,
        ),
        nullable=False,
    )


class EvaluationCaseDispatchRecord(Base):
    __tablename__ = "evaluation_case_dispatches"
    __table_args__ = (
        UniqueConstraint(
            "case_run_id",
            name="uq_evaluation_case_dispatches_case_run_id",
        ),
        Index(
            "ix_evaluation_case_dispatches_pending",
            "published_at",
            "failed_at",
            "available_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    case_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_case_runs.id"),
        nullable=False,
    )
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_runs.id"),
        nullable=False,
    )
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_datasets.id"),
        nullable=False,
    )
    dataset_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_dataset_versions.id"),
        nullable=False,
    )
    dataset_version_number: Mapped[int] = mapped_column(nullable=False)
    case_key: Mapped[str] = mapped_column(String(100), nullable=False)
    attempts: Mapped[int] = mapped_column(nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class EvaluationCaseResultRecord(Base):
    __tablename__ = "evaluation_case_results"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "case_key",
            name="uq_evaluation_case_results_run_case_key",
        ),
        UniqueConstraint(
            "task_id",
            name="uq_evaluation_case_results_task_id",
        ),
        Index("ix_evaluation_case_results_run_id", "run_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_runs.id"),
        nullable=False,
    )
    dataset_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_dataset_versions.id"),
        nullable=False,
    )
    case_key: Mapped[str] = mapped_column(String(100), nullable=False)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
    )
    agent_result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    performance: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
