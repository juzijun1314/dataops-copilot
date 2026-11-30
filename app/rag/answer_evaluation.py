from typing import Protocol

from pydantic import BaseModel, Field, model_validator

from app.rag.generation import GroundedAnswer


class AnswerEvaluationError(Exception):
    """The generated answer cannot be evaluated reliably."""


class AnswerEvaluationCase(BaseModel):
    query: str = Field(min_length=1)
    should_refuse: bool
    relevant_chunk_ids: set[str] = Field(default_factory=set)

    @model_validator(mode="after")
    def require_relevant_evidence_for_answerable_case(
        self,
    ) -> "AnswerEvaluationCase":
        if not self.should_refuse and not self.relevant_chunk_ids:
            raise ValueError(
                "an answerable case must contain relevant_chunk_ids"
            )
        if any(chunk_id == "" for chunk_id in self.relevant_chunk_ids):
            raise ValueError("relevant_chunk_ids must not contain empty IDs")
        return self


class AnswerCaseMetrics(BaseModel):
    query: str
    expected_refusal: bool
    actual_refusal: bool
    refusal_correct: bool
    cited_chunk_ids: list[str]
    relevant_cited_chunk_ids: set[str]
    citation_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    citation_recall: float | None = Field(default=None, ge=0.0, le=1.0)


class AnswerEvaluationReport(BaseModel):
    case_count: int = Field(ge=1)
    answerable_case_count: int = Field(ge=0)
    refusal_accuracy: float = Field(ge=0.0, le=1.0)
    mean_citation_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    mean_citation_recall: float | None = Field(default=None, ge=0.0, le=1.0)
    cases: list[AnswerCaseMetrics]


class EvaluationAnswerGenerator(Protocol):
    async def answer(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> GroundedAnswer: ...


class AnswerEvaluator:
    def __init__(self, generator: EvaluationAnswerGenerator) -> None:
        self._generator = generator

    async def evaluate(
        self,
        cases: list[AnswerEvaluationCase],
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> AnswerEvaluationReport:
        if not cases:
            raise ValueError("cases must not be empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if candidate_k < top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")

        case_metrics: list[AnswerCaseMetrics] = []
        for case in cases:
            answer = await self._generator.answer(
                case.query,
                top_k=top_k,
                candidate_k=candidate_k,
            )
            case_metrics.append(self._measure_case(case, answer))

        answerable_metrics = [
            item
            for item in case_metrics
            if not item.expected_refusal
        ]
        answerable_count = len(answerable_metrics)
        return AnswerEvaluationReport(
            case_count=len(case_metrics),
            answerable_case_count=answerable_count,
            refusal_accuracy=(
                sum(item.refusal_correct for item in case_metrics)
                / len(case_metrics)
            ),
            mean_citation_precision=(
                None
                if not answerable_metrics
                else sum(
                    item.citation_precision or 0.0
                    for item in answerable_metrics
                )
                / answerable_count
            ),
            mean_citation_recall=(
                None
                if not answerable_metrics
                else sum(
                    item.citation_recall or 0.0
                    for item in answerable_metrics
                )
                / answerable_count
            ),
            cases=case_metrics,
        )

    def _measure_case(
        self,
        case: AnswerEvaluationCase,
        answer: GroundedAnswer,
    ) -> AnswerCaseMetrics:
        cited_ids = [citation.chunk_id for citation in answer.citations]
        if len(cited_ids) != len(set(cited_ids)):
            raise AnswerEvaluationError(
                "Generated answer contains duplicate cited chunk IDs"
            )

        relevant_cited_ids = set(cited_ids) & case.relevant_chunk_ids
        if case.should_refuse:
            citation_precision = None
            citation_recall = None
        else:
            citation_precision = (
                len(relevant_cited_ids) / len(cited_ids)
                if cited_ids
                else 0.0
            )
            citation_recall = (
                len(relevant_cited_ids) / len(case.relevant_chunk_ids)
            )

        return AnswerCaseMetrics(
            query=case.query,
            expected_refusal=case.should_refuse,
            actual_refusal=answer.refused,
            refusal_correct=case.should_refuse == answer.refused,
            cited_chunk_ids=cited_ids,
            relevant_cited_chunk_ids=relevant_cited_ids,
            citation_precision=citation_precision,
            citation_recall=citation_recall,
        )
