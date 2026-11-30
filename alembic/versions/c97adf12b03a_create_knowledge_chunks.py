"""create knowledge chunks

Revision ID: c97adf12b03a
Revises: 1700f74922e9
Create Date: 2026-10-19 10:00:00

"""
from collections.abc import Sequence

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa


revision: str = "c97adf12b03a"
down_revision: str | Sequence[str] | None = "1700f74922e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    embedding_type = Vector(3).with_variant(sa.JSON(), "sqlite")
    op.create_table(
        "knowledge_chunks",
        sa.Column("chunk_id", sa.String(length=200), nullable=False),
        sa.Column("document_id", sa.String(length=200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("start_character", sa.Integer(), nullable=False),
        sa.Column("end_character", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=1000), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("embedding", embedding_type, nullable=False),
        sa.PrimaryKeyConstraint("chunk_id"),
    )
    op.create_index(
        "ix_knowledge_chunks_document_id_position",
        "knowledge_chunks",
        ["document_id", "position"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_knowledge_chunks_document_id_position",
        table_name="knowledge_chunks",
    )
    op.drop_table("knowledge_chunks")
