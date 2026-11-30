import asyncio

import pytest

from app.rag.chunking import DocumentChunk
from app.rag.evaluation import (
    RetrievalCase,
    RetrievalEvaluationError,
    RetrievalEvaluator,
)
from app.rag.reranking import RerankedResult


def result(chunk_id: str, rank: int) -> RerankedResult:
    return RerankedResult(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            document_id="runbook",
            position=rank - 1,
            content=f"content for {chunk_id}",
            start_character=0,
            end_character=10,
            source=f"runbooks/{chunk_id}.md",
        ),
        rerank_score=1 / rank,
        retrieval_score=0.01,
        original_rank=rank,
        semantic_rank=rank,
        keyword_rank=rank,
    )


class MappingRetriever:
    def __init__(self, ids_by_query: dict[str, list[str]]) -> None:
        self._ids_by_query = ids_by_query

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> list[RerankedResult]:
        return [
            result(chunk_id, rank)
            for rank, chunk_id in enumerate(
                self._ids_by_query[query][:top_k],
                start=1,
            )
        ]


def run_async(coro):
    return asyncio.run(coro)


def test_evaluator_calculates_recall_mrr_and_hit_rate() -> None:
    evaluator = RetrievalEvaluator(
        MappingRetriever(
            {
                "query-one": ["a", "x"],
                "query-two": ["x", "c"],
                "query-three": ["x", "y"],
            }
        )
    )

    report = run_async(
        evaluator.evaluate(
            [
                RetrievalCase(
                    query="query-one",
                    relevant_chunk_ids={"a", "b"},
                ),
                RetrievalCase(
                    query="query-two",
                    relevant_chunk_ids={"c"},
                ),
                RetrievalCase(
                    query="query-three",
                    relevant_chunk_ids={"z"},
                ),
            ],
            top_k=2,
        )
    )

    assert report.case_count == 3
    assert report.mean_recall_at_k == pytest.approx(0.5)
    assert report.mean_reciprocal_rank == pytest.approx(0.5)
    assert report.hit_rate_at_k == pytest.approx(2 / 3)
    assert report.cases[0].recall_at_k == pytest.approx(0.5)
    assert report.cases[0].reciprocal_rank == pytest.approx(1.0)
    assert report.cases[1].reciprocal_rank == pytest.approx(0.5)
    assert report.cases[2].hit_at_k is False


def test_evaluator_rejects_duplicate_retrieval_results() -> None:
    evaluator = RetrievalEvaluator(MappingRetriever({"query": ["a", "a"]}))

    with pytest.raises(RetrievalEvaluationError, match="duplicate"):
        run_async(
            evaluator.evaluate(
                [RetrievalCase(query="query", relevant_chunk_ids={"a"})],
                top_k=2,
            )
        )


def test_evaluator_rejects_an_empty_case_list() -> None:
    evaluator = RetrievalEvaluator(MappingRetriever({}))

    with pytest.raises(ValueError, match="cases"):
        run_async(evaluator.evaluate([]))
