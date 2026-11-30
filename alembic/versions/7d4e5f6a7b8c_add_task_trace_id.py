"""add task trace id

Revision ID: 7d4e5f6a7b8c
Revises: 6c3d4e5f6a7b
Create Date: 2026-11-12 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "7d4e5f6a7b8c"
down_revision: str | Sequence[str] | None = "6c3d4e5f6a7b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add and backfill one stable trace ID per existing task."""
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.add_column(
            sa.Column("trace_id", sa.String(length=64), nullable=True)
        )

    op.execute(
        """
        UPDATE tasks
        SET trace_id = REPLACE(CAST(id AS VARCHAR), '-', '')
        WHERE trace_id IS NULL
        """
    )

    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column(
            "trace_id",
            existing_type=sa.String(length=64),
            nullable=False,
        )
        batch_op.create_index(
            "ix_tasks_trace_id",
            ["trace_id"],
            unique=True,
        )


def downgrade() -> None:
    """Remove task trace IDs."""
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_index("ix_tasks_trace_id")
        batch_op.drop_column("trace_id")
