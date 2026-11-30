import asyncio
from typing import Protocol

from pydantic import BaseModel, Field

from app.rag.chunking import DocumentChunk
from app.rag.retrieval import VectorSearchResult
from app.observability.models import TraceContext
from app.observability.tracing import Tracer


class KeywordSearchResult(BaseModel):
    chunk: DocumentChunk
    score: float = Field(ge=0.0)


class KeywordStore(Protocol):
    async def keyword_search(
        self,
        query: str,
        top_k: int,
    ) -> list[KeywordSearchResult]: ...


class SemanticSearch(Protocol):
    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        minimum_score: float | None = None,
        trace_context: TraceContext | None = None,
    ) -> list[VectorSearchResult]: ...


class HybridSearchResult(BaseModel):
    chunk: DocumentChunk
    score: float = Field(gt=0.0)
    semantic_rank: int | None = Field(default=None, ge=1)
    keyword_rank: int | None = Field(default=None, ge=1)


class HybridRetriever:
    def __init__(
        self,
        semantic_retriever: SemanticSearch,
        keyword_store: KeywordStore,
        rrf_k: int = 60,
        semantic_weight: float = 1.0,
        keyword_weight: float = 1.0,
        tracer: Tracer | None = None,
    ) -> None:
        if rrf_k < 1:
            raise ValueError("rrf_k must be at least 1")
        if semantic_weight <= 0 or keyword_weight <= 0:
            raise ValueError("retrieval weights must be positive")

        self._semantic_retriever = semantic_retriever
        self._keyword_store = keyword_store
        self._rrf_k = rrf_k
        self._semantic_weight = semantic_weight
        self._keyword_weight = keyword_weight
        self._tracer = tracer

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
        trace_context: TraceContext | None = None,
    ) -> list[HybridSearchResult]:
        if query.strip() == "":
            raise ValueError("query must not be empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if candidate_k < top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")

        if trace_context is None:
            semantic_call = self._semantic_retriever.retrieve(
                query,
                top_k=candidate_k,
            )
        else:
            semantic_call = self._semantic_retriever.retrieve(
                query,
                top_k=candidate_k,
                trace_context=trace_context,
            )
        semantic_results, keyword_results = await asyncio.gather(
            semantic_call,
            self._keyword_search(query, candidate_k, trace_context),
        )

        chunks: dict[str, DocumentChunk] = {}
        scores: dict[str, float] = {}
        semantic_ranks: dict[str, int] = {}
        keyword_ranks: dict[str, int] = {}

        for rank, semantic_result in enumerate(semantic_results, start=1):
            chunk_id = semantic_result.chunk.chunk_id
            chunks.setdefault(chunk_id, semantic_result.chunk)
            semantic_ranks[chunk_id] = rank
            scores[chunk_id] = scores.get(chunk_id, 0.0) + (
                self._semantic_weight / (self._rrf_k + rank)
            )

        for rank, keyword_result in enumerate(keyword_results, start=1):
            chunk_id = keyword_result.chunk.chunk_id
            chunks.setdefault(chunk_id, keyword_result.chunk)
            keyword_ranks[chunk_id] = rank
            scores[chunk_id] = scores.get(chunk_id, 0.0) + (
                self._keyword_weight / (self._rrf_k + rank)
            )

        results = [
            HybridSearchResult(
                chunk=chunk,
                score=scores[chunk_id],
                semantic_rank=semantic_ranks.get(chunk_id),
                keyword_rank=keyword_ranks.get(chunk_id),
            )
            for chunk_id, chunk in chunks.items()
        ]
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]

    async def _keyword_search(
        self,
        query: str,
        top_k: int,
        trace_context: TraceContext | None,
    ) -> list[KeywordSearchResult]:
        if self._tracer is None or trace_context is None:
            return await self._keyword_store.keyword_search(query, top_k=top_k)

        async with self._tracer.span(
            "keyword.search",
            trace_context,
            {"rag.top_k": top_k},
        ) as scope:
            results = await self._keyword_store.keyword_search(
                query,
                top_k=top_k,
            )
            scope.set_attribute("rag.result_count", len(results))
            return results
