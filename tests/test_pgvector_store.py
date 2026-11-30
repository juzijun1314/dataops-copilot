import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.db.database import Base, create_db_engine, create_session_factory
from app.db.orm_models import KnowledgeChunkRecord
from app.rag.chunking import DocumentChunk
from app.rag.embeddings import EmbeddedChunk
from app.rag.pgvector_store import PgVectorStore
from app.rag.retrieval import VectorStoreError


def run_async(coro):
    return asyncio.run(coro)


def create_store() -> PgVectorStore:
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return PgVectorStore(create_session_factory(engine))


def embedded_chunk(
    chunk_id: str,
    content: str,
    embedding: list[float],
) -> EmbeddedChunk:
    return EmbeddedChunk(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            document_id="kafka-runbook",
            position=0,
            content=content,
            start_character=0,
            end_character=len(content),
            source="runbooks/kafka.md",
            metadata={"tenant_id": "tenant-a"},
        ),
        embedding=embedding,
    )


def test_pgvector_store_persists_and_ranks_chunks() -> None:
    async def scenario() -> None:
        store = create_store()
        await store.upsert(
            [
                embedded_chunk("kafka", "Kafka lag", [1.0, 0.0, 0.0]),
                embedded_chunk("postgres", "Postgres lock", [0.0, 1.0, 0.0]),
            ]
        )

        results = await store.search([0.9, 0.1, 0.0], top_k=1)

        assert len(results) == 1
        assert results[0].chunk.chunk_id == "kafka"
        assert results[0].chunk.metadata == {"tenant_id": "tenant-a"}

    run_async(scenario())


def test_pgvector_store_upsert_replaces_the_same_chunk_id() -> None:
    async def scenario() -> None:
        store = create_store()
        await store.upsert(
            [embedded_chunk("same", "old", [1.0, 0.0, 0.0])]
        )
        await store.upsert(
            [embedded_chunk("same", "new", [0.0, 1.0, 0.0])]
        )

        results = await store.search([0.0, 1.0, 0.0], top_k=10)

        assert len(results) == 1
        assert results[0].chunk.content == "new"
        assert results[0].score == pytest.approx(1.0)

    run_async(scenario())


def test_pgvector_store_applies_minimum_score() -> None:
    async def scenario() -> None:
        store = create_store()
        await store.upsert(
            [
                embedded_chunk("related", "related", [1.0, 0.0, 0.0]),
                embedded_chunk("unrelated", "unrelated", [0.0, 1.0, 0.0]),
            ]
        )

        results = await store.search(
            [1.0, 0.0, 0.0],
            top_k=10,
            minimum_score=0.5,
        )

        assert [item.chunk.chunk_id for item in results] == ["related"]

    run_async(scenario())


def test_pgvector_store_rejects_the_wrong_dimension() -> None:
    store = create_store()

    with pytest.raises(VectorStoreError, match="3 dimensions"):
        run_async(
            store.upsert(
                [embedded_chunk("bad", "bad", [1.0, 0.0])]
            )
        )


def test_postgres_vector_expression_uses_cosine_distance_operator() -> None:
    distance = KnowledgeChunkRecord.embedding.cosine_distance(
        [1.0, 0.0, 0.0]
    )
    statement = select(KnowledgeChunkRecord).order_by(distance).limit(3)

    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "knowledge_chunks.embedding <=>" in sql
