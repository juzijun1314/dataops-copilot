"""add task updated_at

Revision ID: 53266bbcb7de
Revises: b0e8c9a4a548
Create Date: 2026-09-24 16:40:47.633043

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "53266bbcb7de"
down_revision: str | Sequence[str] | None = "b0e8c9a4a548"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing tasks were last updated when they were created.
    op.add_column("tasks", sa.Column("updated_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE tasks SET updated_at = created_at WHERE updated_at IS NULL")

    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(),
            nullable=False,
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tasks", "updated_at")
