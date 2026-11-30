"""create tool audit records

Revision ID: e41f2a3b4c5d
Revises: d30e1f2a3b4c
Create Date: 2026-11-18 01:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "e41f2a3b4c5d"
down_revision: str | Sequence[str] | None = "d30e1f2a3b4c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tool_audit_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=100), nullable=False),
        sa.Column("resource_id", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("error_type", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("operation_id"),
    )
    op.create_index(
        "ix_tool_audit_actor_started",
        "tool_audit_records",
        ["actor_id", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_tool_audit_resource_started",
        "tool_audit_records",
        ["resource_id", "started_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_tool_audit_resource_started",
        table_name="tool_audit_records",
    )
    op.drop_index(
        "ix_tool_audit_actor_started",
        table_name="tool_audit_records",
    )
    op.drop_table("tool_audit_records")
