import asyncio

from app.rag.chunking import DocumentChunk
from app.rag.embeddings import ChunkEmbeddingService, EmbeddedChunk
from app.rag.retrieval import (
    SemanticRetriever,
    VectorSearchResult,
)


class MappingEmbeddingProvider:
    def __init__(self, vectors_by_text: dict[str, list[float]]) -> None:
        self._vectors_by_text = vectors_by_text

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vectors_by_text[text] for text in texts]


class FakeVectorStore:
    """Protocol fake; production vector state lives only in PostgreSQL."""

    def __init__(self, results: list[VectorSearchResult]) -> None:
        self.results = results
        self.search_calls: list[tuple[list[float], int, float | None]] = []

    async def upsert(self, chunks: list[EmbeddedChunk]) -> None:
        raise AssertionError("SemanticRetriever must not write during retrieval")

    async def search(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None = None,
    ) -> list[VectorSearchResult]:
        self.search_calls.append((query_embedding, top_k, minimum_score))
        return self.results[:top_k]


def run_async(coro):
    return asyncio.run(coro)


def create_chunk(chunk_id: str, content: str) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=chunk_id,
        document_id="runbook",
        position=0,
        content=content,
        start_character=0,
        end_character=len(content),
        source=f"runbooks/{chunk_id}.md",
    )


def test_retriever_embeds_query_and_delegates_search_limits() -> None:
    async def scenario() -> None:
        vectors = {
            "Kafka consumer lag": [1.0, 0.0],
            "Consumer backlog recovery": [0.8, 0.2],
            "PostgreSQL lock timeout": [0.0, 1.0],
            "Why is the consumer delayed?": [0.9, 0.1],
        }
        embedding_service = ChunkEmbeddingService(
            MappingEmbeddingProvider(vectors)
        )
        store = FakeVectorStore(
            [
                VectorSearchResult(
                    chunk=create_chunk("kafka-lag", "Kafka consumer lag"),
                    score=0.99,
                ),
                VectorSearchResult(
                    chunk=create_chunk(
                        "consumer-recovery", "Consumer backlog recovery"
                    ),
                    score=0.95,
                ),
            ]
        )
        retriever = SemanticRetriever(embedding_service, store)

        results = await retriever.retrieve(
            "Why is the consumer delayed?",
            top_k=2,
            minimum_score=0.5,
        )

        assert [result.chunk.chunk_id for result in results] == [
            "kafka-lag",
            "consumer-recovery",
        ]
        assert store.search_calls == [([0.9, 0.1], 2, 0.5)]

    run_async(scenario())
