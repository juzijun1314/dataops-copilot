"""create conversation sessions

Revision ID: f52a3b4c5d6e
Revises: e41f2a3b4c5d
Create Date: 2026-11-19 12:30:00.000000
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "f52a3b4c5d6e"
down_revision: str | Sequence[str] | None = "e41f2a3b4c5d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conversation_sessions_actor_updated",
        "conversation_sessions",
        ["actor_id", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_conversation_sessions_actor_updated",
        table_name="conversation_sessions",
    )
    op.drop_table("conversation_sessions")
