"""add evaluation performance

Revision ID: c29d0e1f2a3b
Revises: b18c9d0e1f2a
Create Date: 2026-11-17 03:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "c29d0e1f2a3b"
down_revision: str | Sequence[str] | None = "b18c9d0e1f2a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evaluation_case_results",
        sa.Column("performance", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("evaluation_case_results", "performance")
