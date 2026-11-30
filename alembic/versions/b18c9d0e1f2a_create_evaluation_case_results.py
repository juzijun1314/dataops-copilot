"""create evaluation case results

Revision ID: b18c9d0e1f2a
Revises: a07b8c9d0e1f
Create Date: 2026-11-17 01:30:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "b18c9d0e1f2a"
down_revision: str | Sequence[str] | None = "a07b8c9d0e1f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluation_case_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("case_key", sa.String(length=100), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("agent_result", sa.JSON(), nullable=False),
        sa.Column("evaluation", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["evaluation_runs.id"]),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["evaluation_dataset_versions.id"],
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "case_key",
            name="uq_evaluation_case_results_run_case_key",
        ),
        sa.UniqueConstraint(
            "task_id",
            name="uq_evaluation_case_results_task_id",
        ),
    )
    op.create_index(
        "ix_evaluation_case_results_run_id",
        "evaluation_case_results",
        ["run_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_evaluation_case_results_run_id",
        table_name="evaluation_case_results",
    )
    op.drop_table("evaluation_case_results")
