import asyncio

import pytest

from app.rag.answer_evaluation import (
    AnswerEvaluationCase,
    AnswerEvaluationError,
    AnswerEvaluator,
)
from app.rag.generation import AnswerCitation, GroundedAnswer


def answer(
    cited_chunk_ids: list[str],
    refused: bool = False,
) -> GroundedAnswer:
    return GroundedAnswer(
        answer="insufficient evidence" if refused else "generated answer",
        citations=[
            AnswerCitation(
                evidence_id=f"E{index}",
                chunk_id=chunk_id,
                source=f"runbooks/{chunk_id}.md",
                start_character=0,
                end_character=10,
            )
            for index, chunk_id in enumerate(cited_chunk_ids, start=1)
        ],
        refused=refused,
    )


class MappingAnswerGenerator:
    def __init__(self, answers_by_query: dict[str, GroundedAnswer]) -> None:
        self._answers_by_query = answers_by_query

    async def answer(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> GroundedAnswer:
        return self._answers_by_query[query]


def run_async(coro):
    return asyncio.run(coro)


def test_answer_evaluator_calculates_refusal_and_citation_metrics() -> None:
    evaluator = AnswerEvaluator(
        MappingAnswerGenerator(
            {
                "answerable": answer(["a", "x"]),
                "should-refuse": answer([], refused=True),
                "missed-answer": answer([], refused=True),
            }
        )
    )

    report = run_async(
        evaluator.evaluate(
            [
                AnswerEvaluationCase(
                    query="answerable",
                    should_refuse=False,
                    relevant_chunk_ids={"a", "b"},
                ),
                AnswerEvaluationCase(
                    query="should-refuse",
                    should_refuse=True,
                ),
                AnswerEvaluationCase(
                    query="missed-answer",
                    should_refuse=False,
                    relevant_chunk_ids={"c"},
                ),
            ]
        )
    )

    assert report.case_count == 3
    assert report.answerable_case_count == 2
    assert report.refusal_accuracy == pytest.approx(2 / 3)
    assert report.mean_citation_precision == pytest.approx(0.25)
    assert report.mean_citation_recall == pytest.approx(0.25)
    assert report.cases[0].citation_precision == pytest.approx(0.5)
    assert report.cases[0].citation_recall == pytest.approx(0.5)
    assert report.cases[1].citation_precision is None
    assert report.cases[2].refusal_correct is False


def test_answer_evaluator_rejects_duplicate_citations() -> None:
    evaluator = AnswerEvaluator(
        MappingAnswerGenerator({"query": answer(["a", "a"])})
    )

    with pytest.raises(AnswerEvaluationError, match="duplicate"):
        run_async(
            evaluator.evaluate(
                [
                    AnswerEvaluationCase(
                        query="query",
                        should_refuse=False,
                        relevant_chunk_ids={"a"},
                    )
                ]
            )
        )


def test_answerable_case_requires_relevant_evidence_labels() -> None:
    with pytest.raises(ValueError, match="relevant_chunk_ids"):
        AnswerEvaluationCase(query="query", should_refuse=False)
