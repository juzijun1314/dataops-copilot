"""create task attempts

Revision ID: 4a1b2c3d4e5f
Revises: 0f2b3c4d5e6f
Create Date: 2026-11-02 12:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "4a1b2c3d4e5f"
down_revision: str | Sequence[str] | None = "0f2b3c4d5e6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "RUNNING",
                "SUCCESS",
                "FAILED",
                "TIMED_OUT",
                name="task_attempt_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("lease_token", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id",
            "attempt_number",
            name="uq_task_attempts_task_id_attempt_number",
        ),
    )
    op.create_index(
        "ix_task_attempts_task_id_started_at",
        "task_attempts",
        ["task_id", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_task_attempts_status_heartbeat_at",
        "task_attempts",
        ["status", "heartbeat_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_task_attempts_status_heartbeat_at",
        table_name="task_attempts",
    )
    op.drop_index(
        "ix_task_attempts_task_id_started_at",
        table_name="task_attempts",
    )
    op.drop_table("task_attempts")
