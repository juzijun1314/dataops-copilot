"""add tasks status created_at index

Revision ID: b0e8c9a4a548
Revises: a25696a21fd0
Create Date: 2026-09-24 16:07:49.592583

"""
from collections.abc import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "b0e8c9a4a548"
down_revision: str | Sequence[str] | None = "a25696a21fd0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Support GET /tasks?status=... ordered by created_at.
    op.create_index(
        "ix_tasks_status_created_at",
        "tasks",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Remove the index added in upgrade().
    op.drop_index("ix_tasks_status_created_at", table_name="tasks")
