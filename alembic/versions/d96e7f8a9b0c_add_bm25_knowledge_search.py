"""add BM25 index for knowledge chunks

Revision ID: d96e7f8a9b0c
Revises: c85d6e7f8a9b
Create Date: 2026-11-23 00:00:00

"""

from collections.abc import Sequence

from alembic import op


revision: str = "d96e7f8a9b0c"
down_revision: str | Sequence[str] | None = "c85d6e7f8a9b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # pg_search is a preloaded PostgreSQL extension supplied by the ParadeDB
    # image. CASCADE also ensures its pgvector dependency is available.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_search CASCADE")
    op.execute(
        """
        CREATE INDEX ix_knowledge_chunks_bm25
        ON knowledge_chunks
        USING paradedb (
            chunk_id,
            (content::pdb.jieba('chinese_convert=t2s'))
        )
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_bm25")
