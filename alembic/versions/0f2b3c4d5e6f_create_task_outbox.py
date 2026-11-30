"""create task outbox

Revision ID: 0f2b3c4d5e6f
Revises: c97adf12b03a
Create Date: 2026-10-26 12:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0f2b3c4d5e6f"
down_revision: str | Sequence[str] | None = "c97adf12b03a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("failed_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_task_outbox_unpublished_available",
        "task_outbox",
        ["published_at", "available_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_task_outbox_unpublished_available",
        table_name="task_outbox",
    )
    op.drop_table("task_outbox")
