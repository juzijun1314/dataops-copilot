"""expand task status storage for newer states

Revision ID: 6c3d4e5f6a7b
Revises: 5b2c3d4e5f6a
Create Date: 2026-11-04 12:30:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "6c3d4e5f6a7b"
down_revision: str | Sequence[str] | None = "5b2c3d4e5f6a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column(
            "status",
            type_=sa.String(length=20),
            existing_type=sa.String(length=9),
            existing_nullable=False,
        )
    with op.batch_alter_table("task_events") as batch_op:
        batch_op.alter_column(
            "from_status",
            type_=sa.String(length=20),
            existing_type=sa.String(length=9),
            existing_nullable=True,
        )
        batch_op.alter_column(
            "to_status",
            type_=sa.String(length=20),
            existing_type=sa.String(length=9),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("task_events") as batch_op:
        batch_op.alter_column(
            "to_status",
            type_=sa.String(length=9),
            existing_type=sa.String(length=20),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "from_status",
            type_=sa.String(length=9),
            existing_type=sa.String(length=20),
            existing_nullable=True,
        )
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column(
            "status",
            type_=sa.String(length=9),
            existing_type=sa.String(length=20),
            existing_nullable=False,
        )
