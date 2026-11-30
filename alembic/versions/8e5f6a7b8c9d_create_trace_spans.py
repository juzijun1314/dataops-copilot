"""create trace spans

Revision ID: 8e5f6a7b8c9d
Revises: 7d4e5f6a7b8c
Create Date: 2026-11-12 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "8e5f6a7b8c9d"
down_revision: str | Sequence[str] | None = "7d4e5f6a7b8c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "trace_spans",
        sa.Column("span_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("parent_span_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("error_type", sa.String(length=200), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["attempt_id"], ["task_attempts.id"]),
        sa.PrimaryKeyConstraint("span_id"),
    )
    op.create_index(
        "ix_trace_spans_trace_id_started_at",
        "trace_spans",
        ["trace_id", "started_at"],
    )
    op.create_index(
        "ix_trace_spans_attempt_id_started_at",
        "trace_spans",
        ["attempt_id", "started_at"],
    )
    op.create_index(
        "ix_trace_spans_parent_span_id",
        "trace_spans",
        ["parent_span_id"],
    )
    op.create_index(
        "ix_trace_spans_name_started_at",
        "trace_spans",
        ["name", "started_at"],
    )
    op.create_index(
        "ix_trace_spans_status_started_at",
        "trace_spans",
        ["status", "started_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_trace_spans_status_started_at", table_name="trace_spans")
    op.drop_index("ix_trace_spans_name_started_at", table_name="trace_spans")
    op.drop_index("ix_trace_spans_parent_span_id", table_name="trace_spans")
    op.drop_index("ix_trace_spans_attempt_id_started_at", table_name="trace_spans")
    op.drop_index("ix_trace_spans_trace_id_started_at", table_name="trace_spans")
    op.drop_table("trace_spans")
