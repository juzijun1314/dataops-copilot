import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import KnowledgeChunkRecord
from app.rag.chunking import DocumentChunk
from app.rag.embeddings import EmbeddedChunk
from app.rag.pgvector_store import PgVectorStore
from tests.integration_config import POSTGRES_SKIP_REASON, TEST_POSTGRES_URL


def embedded_chunk(
    chunk_id: str,
    content: str,
    embedding: list[float],
) -> EmbeddedChunk:
    return EmbeddedChunk(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            document_id="pgvector-integration-test",
            position=0,
            content=content,
            start_character=0,
            end_character=len(content),
            source="tests/pgvector.md",
            metadata={"test": True},
        ),
        embedding=embedding,
    )


@pytest.mark.skipif(
    TEST_POSTGRES_URL is None,
    reason=POSTGRES_SKIP_REASON,
)
def test_pgvector_store_uses_real_postgres_distance_search() -> None:
    async def scenario() -> None:
        assert TEST_POSTGRES_URL is not None
        engine = create_db_engine(TEST_POSTGRES_URL)
        session_factory = create_session_factory(engine)
        store = PgVectorStore(session_factory)
        unique_suffix = uuid4().hex
        kafka_id = f"integration-kafka-{unique_suffix}"
        postgres_id = f"integration-postgres-{unique_suffix}"
        chunk_ids = [kafka_id, postgres_id]

        assert engine.dialect.name == "postgresql"
        try:
            await store.upsert(
                [
                    embedded_chunk(kafka_id, "Kafka consumer lag", [1.0, 0.0, 0.0]),
                    embedded_chunk(
                        postgres_id,
                        "PostgreSQL lock timeout",
                        [0.0, 1.0, 0.0],
                    ),
                ]
            )

            results = await store.search(
                [1.0, 0.0, 0.0],
                top_k=2,
                minimum_score=0.5,
            )

            matching_results = [
                item for item in results if item.chunk.chunk_id in chunk_ids
            ]
            assert [item.chunk.chunk_id for item in matching_results] == [kafka_id]
            assert matching_results[0].score == pytest.approx(1.0)
        finally:
            with session_factory.begin() as session:
                session.execute(
                    delete(KnowledgeChunkRecord).where(
                        KnowledgeChunkRecord.chunk_id.in_(chunk_ids)
                    )
                )
            engine.dispose()

    asyncio.run(scenario())


@pytest.mark.skipif(
    TEST_POSTGRES_URL is None,
    reason=POSTGRES_SKIP_REASON,
)
def test_pgvector_store_uses_real_postgres_bm25_search() -> None:
    async def scenario() -> None:
        assert TEST_POSTGRES_URL is not None
        engine = create_db_engine(TEST_POSTGRES_URL)
        session_factory = create_session_factory(engine)
        store = PgVectorStore(session_factory)
        unique_suffix = uuid4().hex
        matching_id = f"integration-error-code-{unique_suffix}"
        unrelated_id = f"integration-unrelated-{unique_suffix}"
        chunk_ids = [matching_id, unrelated_id]

        assert engine.dialect.name == "postgresql"
        try:
            await store.upsert(
                [
                    embedded_chunk(
                        matching_id,
                        "Investigate ERR_CONN_RESET in the gateway",
                        [1.0, 0.0, 0.0],
                    ),
                    embedded_chunk(
                        unrelated_id,
                        "PostgreSQL lock timeout",
                        [0.0, 1.0, 0.0],
                    ),
                ]
            )

            results = await store.keyword_search("ERR_CONN_RESET", top_k=10)

            matching_results = [
                item for item in results if item.chunk.chunk_id in chunk_ids
            ]
            assert [item.chunk.chunk_id for item in matching_results] == [matching_id]
            assert matching_results[0].score > 0
        finally:
            with session_factory.begin() as session:
                session.execute(
                    delete(KnowledgeChunkRecord).where(
                        KnowledgeChunkRecord.chunk_id.in_(chunk_ids)
                    )
                )
            engine.dispose()

    asyncio.run(scenario())
