"""add run list index

Revision ID: b74c5d6e7f8a
Revises: a63b4c5d6e7f
Create Date: 2026-11-20 10:00:00.000000
"""
from collections.abc import Sequence

from alembic import op


revision: str = "b74c5d6e7f8a"
down_revision: str | Sequence[str] | None = "a63b4c5d6e7f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_tasks_actor_name_created",
        "tasks",
        ["actor_id", "name", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_tasks_actor_name_status_created",
        "tasks",
        ["actor_id", "name", "status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tasks_actor_name_status_created", table_name="tasks")
    op.drop_index("ix_tasks_actor_name_created", table_name="tasks")
