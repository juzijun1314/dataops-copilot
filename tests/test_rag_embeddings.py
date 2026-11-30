import asyncio
import math

import pytest

from app.rag.chunking import DocumentChunk
from app.rag.embeddings import (
    ChunkEmbeddingService,
    EmbeddingResponseError,
    cosine_similarity,
)


class FakeEmbeddingProvider:
    def __init__(self, vectors: list[list[float]]) -> None:
        self._vectors = vectors
        self.received_texts: list[str] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.received_texts = texts
        return self._vectors


def run_async(coro):
    return asyncio.run(coro)


def create_chunk(position: int, content: str) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=f"runbook:{position}",
        document_id="runbook",
        position=position,
        content=content,
        start_character=position * 10,
        end_character=position * 10 + len(content),
        source="runbooks/example.md",
    )


def test_embedding_service_batches_chunk_texts_and_preserves_order() -> None:
    provider = FakeEmbeddingProvider([[1.0, 0.0], [0.0, 1.0]])
    service = ChunkEmbeddingService(provider)
    chunks = [
        create_chunk(0, "Kafka consumer lag"),
        create_chunk(1, "PostgreSQL lock timeout"),
    ]

    embedded_chunks = run_async(service.embed_chunks(chunks))

    assert provider.received_texts == [
        "Kafka consumer lag",
        "PostgreSQL lock timeout",
    ]
    assert embedded_chunks[0].chunk.chunk_id == "runbook:0"
    assert embedded_chunks[0].embedding == [1.0, 0.0]
    assert embedded_chunks[1].chunk.chunk_id == "runbook:1"
    assert embedded_chunks[1].embedding == [0.0, 1.0]


def test_embedding_service_embeds_one_query() -> None:
    provider = FakeEmbeddingProvider([[0.8, 0.2]])

    vector = run_async(
        ChunkEmbeddingService(provider).embed_query("consumer backlog")
    )

    assert provider.received_texts == ["consumer backlog"]
    assert vector == [0.8, 0.2]


@pytest.mark.parametrize(
    ("vectors", "message"),
    [
        ([[1.0, 0.0]], "count"),
        ([[1.0], [1.0, 0.0]], "inconsistent dimensions"),
        ([[], []], "must not be empty"),
        ([[math.nan], [1.0]], "non-finite"),
    ],
)
def test_embedding_service_rejects_invalid_provider_responses(
    vectors: list[list[float]],
    message: str,
) -> None:
    service = ChunkEmbeddingService(FakeEmbeddingProvider(vectors))
    chunks = [create_chunk(0, "first"), create_chunk(1, "second")]

    with pytest.raises(EmbeddingResponseError, match=message):
        run_async(service.embed_chunks(chunks))


def test_cosine_similarity_compares_vector_direction() -> None:
    query = [1.0, 0.0]

    assert cosine_similarity(query, [2.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity(query, [0.0, 3.0]) == pytest.approx(0.0)
    assert cosine_similarity(query, [-2.0, 0.0]) == pytest.approx(-1.0)


def test_cosine_similarity_rejects_incompatible_vectors() -> None:
    with pytest.raises(ValueError, match="dimensions"):
        cosine_similarity([1.0, 0.0], [1.0])

    with pytest.raises(ValueError, match="zero vector"):
        cosine_similarity([1.0, 0.0], [0.0, 0.0])
