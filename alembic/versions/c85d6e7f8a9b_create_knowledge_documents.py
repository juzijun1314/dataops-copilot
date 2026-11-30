"""create knowledge documents

Revision ID: c85d6e7f8a9b
Revises: b74c5d6e7f8a
Create Date: 2026-11-20 11:00:00.000000
"""
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from hashlib import sha256

from alembic import op
import sqlalchemy as sa


revision: str = "c85d6e7f8a9b"
down_revision: str | Sequence[str] | None = "b74c5d6e7f8a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("document_id", sa.String(length=180), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("raw_content", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=1000), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding_model", sa.String(length=200), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("chunk_overlap", sa.Integer(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("document_id"),
    )
    op.create_index(
        "ix_knowledge_documents_source",
        "knowledge_documents",
        ["source"],
        unique=False,
    )
    _backfill_existing_documents()


def _backfill_existing_documents() -> None:
    chunks = sa.table(
        "knowledge_chunks",
        sa.column("document_id", sa.String()),
        sa.column("position", sa.Integer()),
        sa.column("content", sa.Text()),
        sa.column("start_character", sa.Integer()),
        sa.column("end_character", sa.Integer()),
        sa.column("source", sa.String()),
        sa.column("metadata", sa.JSON()),
    )
    documents = sa.table(
        "knowledge_documents",
        sa.column("document_id", sa.String()),
        sa.column("title", sa.String()),
        sa.column("raw_content", sa.Text()),
        sa.column("source", sa.String()),
        sa.column("content_hash", sa.String()),
        sa.column("embedding_model", sa.String()),
        sa.column("chunk_size", sa.Integer()),
        sa.column("chunk_overlap", sa.Integer()),
        sa.column("metadata", sa.JSON()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
    )
    grouped: dict[str, list[object]] = defaultdict(list)
    for row in op.get_bind().execute(
        sa.select(chunks).order_by(chunks.c.document_id, chunks.c.position)
    ).mappings():
        grouped[str(row["document_id"])].append(row)
    now = datetime.now(UTC).replace(tzinfo=None)
    payloads = []
    for document_id, rows in grouped.items():
        raw_content = ""
        overlaps = []
        for index, row in enumerate(rows):
            start = int(row["start_character"])
            content = str(row["content"])
            raw_content = raw_content[:start] + content
            if index > 0:
                overlaps.append(int(rows[index - 1]["end_character"]) - start)
        metadata = dict(rows[0]["metadata"] or {})
        title = str(metadata.pop("document_title", document_id))
        payloads.append(
            {
                "document_id": document_id,
                "title": title,
                "raw_content": raw_content,
                "source": str(rows[0]["source"]),
                "content_hash": sha256(raw_content.encode()).hexdigest(),
                "embedding_model": "legacy-unknown",
                "chunk_size": max(len(str(row["content"])) for row in rows),
                "chunk_overlap": max(overlaps, default=0),
                "metadata": metadata,
                "created_at": now,
                "updated_at": now,
            }
        )
    if payloads:
        op.get_bind().execute(sa.insert(documents), payloads)


def downgrade() -> None:
    op.drop_index(
        "ix_knowledge_documents_source",
        table_name="knowledge_documents",
    )
    op.drop_table("knowledge_documents")
