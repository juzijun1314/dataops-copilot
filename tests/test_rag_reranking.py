import asyncio

import pytest

from app.rag.chunking import DocumentChunk
from app.rag.hybrid import HybridSearchResult
from app.rag.reranking import (
    RerankResponseError,
    RerankedResult,
    RerankingRetriever,
    RerankScore,
)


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


def candidate(
    chunk_id: str,
    content: str,
    score: float,
) -> HybridSearchResult:
    return HybridSearchResult(
        chunk=create_chunk(chunk_id, content),
        score=score,
        semantic_rank=1,
        keyword_rank=1,
    )


class FakeCandidateRetriever:
    def __init__(self, results: list[HybridSearchResult]) -> None:
        self._results = results

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> list[HybridSearchResult]:
        return self._results[:top_k]


class FakeRerankProvider:
    def __init__(self, scores: list[RerankScore]) -> None:
        self._scores = scores

    async def rerank(
        self,
        query: str,
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]:
        return self._scores


def run_async(coro):
    return asyncio.run(coro)


def test_reranker_reorders_candidates_and_preserves_retrieval_details() -> None:
    retriever = RerankingRetriever(
        candidate_retriever=FakeCandidateRetriever(
            [
                candidate("generic", "Generic network guide", 0.04),
                candidate("exact", "How to repair ERR_CONN_RESET", 0.03),
                candidate("other", "PostgreSQL lock timeout", 0.02),
            ]
        ),
        provider=FakeRerankProvider(
            [
                RerankScore(chunk_id="exact", score=0.98),
                RerankScore(chunk_id="generic", score=0.60),
                RerankScore(chunk_id="other", score=0.05),
            ]
        ),
    )

    results = run_async(
        retriever.retrieve("How do I repair ERR_CONN_RESET?", top_k=2)
    )

    assert [item.chunk.chunk_id for item in results] == ["exact", "generic"]
    assert results[0] == RerankedResult(
        chunk=create_chunk("exact", "How to repair ERR_CONN_RESET"),
        rerank_score=0.98,
        retrieval_score=0.03,
        original_rank=2,
        semantic_rank=1,
        keyword_rank=1,
    )


@pytest.mark.parametrize(
    ("scores", "message"),
    [
        (
            [
                RerankScore(chunk_id="first", score=0.9),
                RerankScore(chunk_id="first", score=0.8),
            ],
            "duplicate",
        ),
        ([RerankScore(chunk_id="first", score=0.9)], "do not match"),
        (
            [
                RerankScore(chunk_id="first", score=0.9),
                RerankScore(chunk_id="unknown", score=0.8),
            ],
            "do not match",
        ),
    ],
)
def test_reranker_rejects_invalid_provider_results(
    scores: list[RerankScore],
    message: str,
) -> None:
    retriever = RerankingRetriever(
        candidate_retriever=FakeCandidateRetriever(
            [
                candidate("first", "first", 0.04),
                candidate("second", "second", 0.03),
            ]
        ),
        provider=FakeRerankProvider(scores),
    )

    with pytest.raises(RerankResponseError, match=message):
        run_async(retriever.retrieve("query", top_k=1))


def test_reranker_does_not_call_provider_for_no_candidates() -> None:
    class FailingProvider:
        async def rerank(
            self,
            query: str,
            chunks: list[DocumentChunk],
        ) -> list[RerankScore]:
            raise AssertionError("provider must not be called")

    retriever = RerankingRetriever(
        candidate_retriever=FakeCandidateRetriever([]),
        provider=FailingProvider(),
    )

    assert run_async(retriever.retrieve("query")) == []
