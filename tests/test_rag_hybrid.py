import asyncio

import pytest

from app.rag.chunking import DocumentChunk
from app.rag.hybrid import (
    HybridRetriever,
    KeywordSearchResult,
)
from app.rag.retrieval import VectorSearchResult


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


class FakeSemanticRetriever:
    def __init__(self, results: list[VectorSearchResult]) -> None:
        self._results = results

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        minimum_score: float | None = None,
    ) -> list[VectorSearchResult]:
        await asyncio.sleep(0)
        return self._results[:top_k]


class FakeKeywordStore:
    def __init__(self, results: list[KeywordSearchResult]) -> None:
        self._results = results

    async def keyword_search(
        self,
        query: str,
        top_k: int,
    ) -> list[KeywordSearchResult]:
        await asyncio.sleep(0)
        return self._results[:top_k]


def test_hybrid_retriever_fuses_semantic_and_keyword_ranks() -> None:
    async def scenario() -> None:
        shared = create_chunk("shared", "ERR_CONN_RESET connection recovery")
        semantic_only = create_chunk("semantic", "Network recovery guide")
        keyword_only = create_chunk("keyword", "ERR_CONN_RESET reference")
        retriever = HybridRetriever(
            semantic_retriever=FakeSemanticRetriever(
                [
                    VectorSearchResult(chunk=semantic_only, score=0.95),
                    VectorSearchResult(chunk=shared, score=0.90),
                ]
            ),
            keyword_store=FakeKeywordStore(
                [
                    KeywordSearchResult(chunk=keyword_only, score=0.8),
                    KeywordSearchResult(chunk=shared, score=0.7),
                ]
            ),
        )

        results = await retriever.retrieve("ERR_CONN_RESET", top_k=3)

        assert [item.chunk.chunk_id for item in results] == [
            "shared",
            "keyword",
            "semantic",
        ]
        assert results[0].semantic_rank == 2
        assert results[0].keyword_rank == 2
        assert results[1].semantic_rank is None
        assert results[2].keyword_rank is None

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("top_k", "candidate_k", "message"),
    [
        (0, 10, "top_k"),
        (3, 2, "candidate_k"),
    ],
)
def test_hybrid_retriever_rejects_invalid_limits(
    top_k: int,
    candidate_k: int,
    message: str,
) -> None:
    retriever = HybridRetriever(
        semantic_retriever=FakeSemanticRetriever([]),
        keyword_store=FakeKeywordStore([]),
    )

    with pytest.raises(ValueError, match=message):
        asyncio.run(
            retriever.retrieve(
                "query",
                top_k=top_k,
                candidate_k=candidate_k,
            )
        )
