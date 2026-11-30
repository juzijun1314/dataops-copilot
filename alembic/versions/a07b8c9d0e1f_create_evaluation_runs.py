"""create evaluation runs

Revision ID: a07b8c9d0e1f
Revises: 9f6a7b8c9d0e
Create Date: 2026-11-17 00:30:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "a07b8c9d0e1f"
down_revision: str | Sequence[str] | None = "9f6a7b8c9d0e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_number", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"]),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["evaluation_dataset_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_evaluation_runs_dataset_version_created",
        "evaluation_runs",
        ["dataset_version_id", "created_at"],
    )
    op.create_index(
        "ix_evaluation_runs_status_created",
        "evaluation_runs",
        ["status", "created_at"],
    )
    op.create_table(
        "evaluation_case_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("case_key", sa.String(length=100), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.CheckConstraint(
            "position >= 0",
            name="ck_evaluation_case_runs_position",
        ),
        sa.ForeignKeyConstraint(["run_id"], ["evaluation_runs.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "case_key",
            name="uq_evaluation_case_runs_run_case_key",
        ),
        sa.UniqueConstraint(
            "run_id",
            "position",
            name="uq_evaluation_case_runs_run_position",
        ),
        sa.UniqueConstraint(
            "task_id",
            name="uq_evaluation_case_runs_task_id",
        ),
    )
    op.create_index(
        "ix_evaluation_case_runs_run_position",
        "evaluation_case_runs",
        ["run_id", "position"],
    )
    op.create_index(
        "ix_evaluation_case_runs_status",
        "evaluation_case_runs",
        ["status"],
    )
    op.create_table(
        "evaluation_case_dispatches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_run_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_number", sa.Integer(), nullable=False),
        sa.Column("case_key", sa.String(length=100), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("failed_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["case_run_id"],
            ["evaluation_case_runs.id"],
        ),
        sa.ForeignKeyConstraint(["run_id"], ["evaluation_runs.id"]),
        sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"]),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["evaluation_dataset_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "case_run_id",
            name="uq_evaluation_case_dispatches_case_run_id",
        ),
    )
    op.create_index(
        "ix_evaluation_case_dispatches_pending",
        "evaluation_case_dispatches",
        ["published_at", "failed_at", "available_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_evaluation_case_dispatches_pending",
        table_name="evaluation_case_dispatches",
    )
    op.drop_table("evaluation_case_dispatches")
    op.drop_index(
        "ix_evaluation_case_runs_status",
        table_name="evaluation_case_runs",
    )
    op.drop_index(
        "ix_evaluation_case_runs_run_position",
        table_name="evaluation_case_runs",
    )
    op.drop_table("evaluation_case_runs")
    op.drop_index(
        "ix_evaluation_runs_status_created",
        table_name="evaluation_runs",
    )
    op.drop_index(
        "ix_evaluation_runs_dataset_version_created",
        table_name="evaluation_runs",
    )
    op.drop_table("evaluation_runs")
