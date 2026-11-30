from typing import Protocol

from pydantic import BaseModel, Field

from app.rag.chunking import DocumentChunk
from app.rag.embeddings import (
    ChunkEmbeddingService,
    EmbeddedChunk,
)
from app.observability.models import TraceContext
from app.observability.tracing import Tracer


class VectorStoreError(Exception):
    """Stored or queried vectors are incompatible with this vector store."""


class VectorSearchResult(BaseModel):
    chunk: DocumentChunk
    score: float = Field(ge=-1.0, le=1.0)


class VectorStore(Protocol):
    async def upsert(self, chunks: list[EmbeddedChunk]) -> None: ...

    async def search(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None = None,
    ) -> list[VectorSearchResult]: ...


class SemanticRetriever:
    def __init__(
        self,
        embedding_service: ChunkEmbeddingService,
        vector_store: VectorStore,
        tracer: Tracer | None = None,
    ) -> None:
        self._embedding_service = embedding_service
        self._vector_store = vector_store
        self._tracer = tracer

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        minimum_score: float | None = None,
        trace_context: TraceContext | None = None,
    ) -> list[VectorSearchResult]:
        if self._tracer is None or trace_context is None:
            query_embedding = await self._embedding_service.embed_query(query)
            return await self._vector_store.search(
                query_embedding=query_embedding,
                top_k=top_k,
                minimum_score=minimum_score,
            )

        async with self._tracer.span(
            "embedding.query",
            trace_context,
            {"embedding.input_count": 1},
        ) as scope:
            query_embedding = await self._embedding_service.embed_query(query)
            scope.set_attribute(
                "embedding.vector_dimensions",
                len(query_embedding),
            )

        async with self._tracer.span(
            "vector.search",
            trace_context,
            {
                "rag.top_k": top_k,
                "rag.minimum_score": minimum_score,
            },
        ) as scope:
            results = await self._vector_store.search(
                query_embedding=query_embedding,
                top_k=top_k,
                minimum_score=minimum_score,
            )
            scope.set_attribute("rag.result_count", len(results))
            return results
