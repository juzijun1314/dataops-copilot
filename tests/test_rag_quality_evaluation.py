import asyncio

import pytest

from app.clients.llm_client import StructuredLLMResponse
from app.rag.generation import AnswerCitation, GroundedAnswer
from app.rag.quality_evaluation import (
    AnswerQualityCase,
    AnswerQualityEvaluationError,
    AnswerQualityEvaluator,
    AnswerQualityJudgment,
    StructuredAnswerQualityJudge,
)


def grounded_answer(
    text: str,
    chunk_ids: list[str],
    refused: bool = False,
) -> GroundedAnswer:
    return GroundedAnswer(
        answer=text,
        refused=refused,
        citations=[
            AnswerCitation(
                evidence_id=f"E{index}",
                chunk_id=chunk_id,
                source=f"docs/{chunk_id}.md",
                start_character=0,
                end_character=20,
            )
            for index, chunk_id in enumerate(chunk_ids, start=1)
        ],
    )


class MappingGenerator:
    def __init__(self, answers: dict[str, GroundedAnswer]) -> None:
        self._answers = answers

    async def answer(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> GroundedAnswer:
        return self._answers[query]


class MappingJudge:
    def __init__(self, judgments: dict[str, AnswerQualityJudgment]) -> None:
        self._judgments = judgments
        self.calls: list[dict[str, object]] = []

    async def judge(
        self,
        query: str,
        answer: str,
        cited_evidence: dict[str, str],
        reference_answer: str,
    ) -> AnswerQualityJudgment:
        self.calls.append(
            {
                "query": query,
                "answer": answer,
                "cited_evidence": cited_evidence,
                "reference_answer": reference_answer,
            }
        )
        return self._judgments[query]


class CapturingStructuredClient:
    def __init__(self, judgment: AnswerQualityJudgment) -> None:
        self._judgment = judgment
        self.messages = []
        self.response_model = None

    async def complete_structured(
        self,
        messages,
        response_model,
        max_output_tokens: int = 512,
    ):
        self.messages = messages
        self.response_model = response_model
        return StructuredLLMResponse(output=self._judgment)


def run_async(coro):
    return asyncio.run(coro)


def test_quality_evaluator_judges_only_evidence_actually_cited() -> None:
    generator = MappingGenerator(
        {
            "timeout": grounded_answer(
                "The default timeout is 30 seconds and it retries three times.",
                ["timeout-config"],
            ),
            "unknown": grounded_answer(
                "I do not have enough evidence.", [], refused=True
            ),
        }
    )
    judge = MappingJudge(
        {
            "timeout": AnswerQualityJudgment(
                groundedness_score=0.5,
                correctness_score=0.5,
                unsupported_claims=["It retries three times."],
                missing_or_incorrect_facts=["No retry count is documented."],
                rationale="Only the timeout claim is supported.",
            )
        }
    )
    evaluator = AnswerQualityEvaluator(generator, judge)

    report = run_async(
        evaluator.evaluate(
            [
                AnswerQualityCase(
                    query="timeout",
                    reference_answer="The default timeout is 30 seconds.",
                    evidence_by_chunk_id={
                        "timeout-config": "The default timeout is 30 seconds.",
                        "unused": "This chunk was not cited.",
                    },
                ),
                AnswerQualityCase(
                    query="unknown",
                    reference_answer="There is insufficient information.",
                    evidence_by_chunk_id={"other": "Unrelated content."},
                ),
            ]
        )
    )

    assert report.case_count == 2
    assert report.judged_case_count == 1
    assert report.mean_groundedness == pytest.approx(0.5)
    assert report.mean_correctness == pytest.approx(0.25)
    assert report.cases[1].judgment is None
    assert judge.calls[0]["cited_evidence"] == {
        "timeout-config": "The default timeout is 30 seconds."
    }


def test_quality_evaluator_rejects_citation_without_evaluation_text() -> None:
    evaluator = AnswerQualityEvaluator(
        MappingGenerator({"query": grounded_answer("answer", ["missing"])}),
        MappingJudge({}),
    )

    with pytest.raises(AnswerQualityEvaluationError, match="missing"):
        run_async(
            evaluator.evaluate(
                [
                    AnswerQualityCase(
                        query="query",
                        reference_answer="reference",
                        evidence_by_chunk_id={"available": "evidence"},
                    )
                ]
            )
        )


def test_structured_quality_judge_builds_separate_groundedness_prompt() -> None:
    expected = AnswerQualityJudgment(
        groundedness_score=1.0,
        correctness_score=1.0,
        rationale="The answer is supported and correct.",
    )
    client = CapturingStructuredClient(expected)
    judge = StructuredAnswerQualityJudge(client)

    actual = run_async(
        judge.judge(
            query="What is the timeout?",
            answer="The timeout is 30 seconds.",
            cited_evidence={"c1": "Default timeout: 30 seconds."},
            reference_answer="The timeout is 30 seconds.",
        )
    )

    assert actual == expected
    assert client.response_model is AnswerQualityJudgment
    assert "Groundedness" in client.messages[0].content
    assert "<chunk id=\"c1\">" in client.messages[1].content
    assert "Reference answer" in client.messages[1].content


def test_quality_judgment_rejects_score_outside_zero_to_one() -> None:
    with pytest.raises(ValueError):
        AnswerQualityJudgment(
            groundedness_score=1.1,
            correctness_score=1.0,
            rationale="invalid score",
        )
