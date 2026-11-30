import math
from typing import Protocol

from pydantic import BaseModel, Field

from app.rag.chunking import DocumentChunk
from app.rag.hybrid import HybridSearchResult
from app.observability.models import TraceContext
from app.observability.tracing import Tracer


class RerankResponseError(Exception):
    """The rerank provider returned scores the application cannot use."""


class RerankScore(BaseModel):
    chunk_id: str = Field(min_length=1)
    score: float = Field(ge=0.0, le=1.0)


class RerankProvider(Protocol):
    async def rerank(
        self,
        query: str,
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]: ...


class CandidateRetriever(Protocol):
    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
        trace_context: TraceContext | None = None,
    ) -> list[HybridSearchResult]: ...


class RerankedResult(BaseModel):
    chunk: DocumentChunk
    rerank_score: float = Field(ge=0.0, le=1.0)
    retrieval_score: float = Field(gt=0.0)
    original_rank: int = Field(ge=1)
    semantic_rank: int | None = Field(default=None, ge=1)
    keyword_rank: int | None = Field(default=None, ge=1)


class RerankingRetriever:
    def __init__(
        self,
        candidate_retriever: CandidateRetriever,
        provider: RerankProvider,
        tracer: Tracer | None = None,
    ) -> None:
        self._candidate_retriever = candidate_retriever
        self._provider = provider
        self._tracer = tracer

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
        trace_context: TraceContext | None = None,
    ) -> list[RerankedResult]:
        if query.strip() == "":
            raise ValueError("query must not be empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if candidate_k < top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")

        if trace_context is None:
            candidates = await self._candidate_retriever.retrieve(
                query,
                top_k=candidate_k,
                candidate_k=candidate_k,
            )
        else:
            candidates = await self._candidate_retriever.retrieve(
                query,
                top_k=candidate_k,
                candidate_k=candidate_k,
                trace_context=trace_context,
            )
        if not candidates:
            return []

        scores = await self._rerank(query, candidates, trace_context)
        scores_by_chunk_id = self._validate_scores(candidates, scores)

        results = [
            RerankedResult(
                chunk=candidate.chunk,
                rerank_score=scores_by_chunk_id[candidate.chunk.chunk_id],
                retrieval_score=candidate.score,
                original_rank=original_rank,
                semantic_rank=candidate.semantic_rank,
                keyword_rank=candidate.keyword_rank,
            )
            for original_rank, candidate in enumerate(candidates, start=1)
        ]
        results.sort(
            key=lambda item: (
                -item.rerank_score,
                item.original_rank,
                item.chunk.chunk_id,
            )
        )
        return results[:top_k]

    async def _rerank(
        self,
        query: str,
        candidates: list[HybridSearchResult],
        trace_context: TraceContext | None,
    ) -> list[RerankScore]:
        chunks = [candidate.chunk for candidate in candidates]
        if self._tracer is None or trace_context is None:
            return await self._provider.rerank(query, chunks)

        async with self._tracer.span(
            "rerank",
            trace_context,
            {"rag.candidate_count": len(candidates)},
        ) as scope:
            scores = await self._provider.rerank(query, chunks)
            scope.set_attribute("rag.result_count", len(scores))
            return scores

    def _validate_scores(
        self,
        candidates: list[HybridSearchResult],
        scores: list[RerankScore],
    ) -> dict[str, float]:
        expected_ids = {candidate.chunk.chunk_id for candidate in candidates}
        returned_ids = [item.chunk_id for item in scores]

        if len(returned_ids) != len(set(returned_ids)):
            raise RerankResponseError("Rerank response contains duplicate chunk IDs")
        if set(returned_ids) != expected_ids:
            raise RerankResponseError(
                "Rerank response chunk IDs do not match the candidates"
            )
        if any(not math.isfinite(item.score) for item in scores):
            raise RerankResponseError("Rerank response contains non-finite scores")

        return {item.chunk_id: item.score for item in scores}
