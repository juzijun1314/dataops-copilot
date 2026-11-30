"""create evaluation datasets

Revision ID: 9f6a7b8c9d0e
Revises: 8e5f6a7b8c9d
Create Date: 2026-11-17 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "9f6a7b8c9d0e"
down_revision: str | Sequence[str] | None = "8e5f6a7b8c9d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluation_datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_evaluation_datasets_name"),
    )
    op.create_table(
        "evaluation_dataset_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "version_number >= 1",
            name="ck_evaluation_dataset_versions_number",
        ),
        sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dataset_id",
            "version_number",
            name="uq_evaluation_dataset_versions_dataset_version",
        ),
    )
    op.create_index(
        "ix_evaluation_dataset_versions_dataset_created",
        "evaluation_dataset_versions",
        ["dataset_id", "created_at"],
    )
    op.create_table(
        "evaluation_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("case_key", sa.String(length=100), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_evaluation_cases_position"),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["evaluation_dataset_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "version_id",
            "case_key",
            name="uq_evaluation_cases_version_case_key",
        ),
        sa.UniqueConstraint(
            "version_id",
            "position",
            name="uq_evaluation_cases_version_position",
        ),
    )
    op.create_index(
        "ix_evaluation_cases_version_position",
        "evaluation_cases",
        ["version_id", "position"],
    )
    op.create_index(
        "ix_evaluation_cases_case_key",
        "evaluation_cases",
        ["case_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_evaluation_cases_case_key", table_name="evaluation_cases")
    op.drop_index(
        "ix_evaluation_cases_version_position",
        table_name="evaluation_cases",
    )
    op.drop_table("evaluation_cases")
    op.drop_index(
        "ix_evaluation_dataset_versions_dataset_created",
        table_name="evaluation_dataset_versions",
    )
    op.drop_table("evaluation_dataset_versions")
    op.drop_table("evaluation_datasets")
