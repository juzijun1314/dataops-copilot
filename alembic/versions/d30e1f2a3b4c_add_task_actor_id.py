"""add task actor id

Revision ID: d30e1f2a3b4c
Revises: c29d0e1f2a3b
Create Date: 2026-11-17 04:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "d30e1f2a3b4c"
down_revision: str | Sequence[str] | None = "c29d0e1f2a3b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("actor_id", sa.String(length=200), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tasks", "actor_id")
