from typing import Protocol

from pydantic import BaseModel, Field, field_validator

from app.rag.reranking import RerankedResult


class RetrievalEvaluationError(Exception):
    """The retrieval output cannot be evaluated reliably."""


class RetrievalCase(BaseModel):
    query: str = Field(min_length=1)
    relevant_chunk_ids: set[str] = Field(min_length=1)

    @field_validator("relevant_chunk_ids")
    @classmethod
    def reject_empty_chunk_ids(cls, value: set[str]) -> set[str]:
        if any(chunk_id == "" for chunk_id in value):
            raise ValueError("relevant_chunk_ids must not contain empty IDs")
        return value


class RetrievalCaseMetrics(BaseModel):
    query: str
    relevant_chunk_ids: set[str]
    retrieved_chunk_ids: list[str]
    relevant_retrieved_ids: set[str]
    recall_at_k: float = Field(ge=0.0, le=1.0)
    reciprocal_rank: float = Field(ge=0.0, le=1.0)
    hit_at_k: bool


class RetrievalEvaluationReport(BaseModel):
    top_k: int = Field(ge=1)
    case_count: int = Field(ge=1)
    mean_recall_at_k: float = Field(ge=0.0, le=1.0)
    mean_reciprocal_rank: float = Field(ge=0.0, le=1.0)
    hit_rate_at_k: float = Field(ge=0.0, le=1.0)
    cases: list[RetrievalCaseMetrics]


class EvaluationRetriever(Protocol):
    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> list[RerankedResult]: ...


class RetrievalEvaluator:
    def __init__(self, retriever: EvaluationRetriever) -> None:
        self._retriever = retriever

    async def evaluate(
        self,
        cases: list[RetrievalCase],
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> RetrievalEvaluationReport:
        if not cases:
            raise ValueError("cases must not be empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if candidate_k < top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")

        case_metrics: list[RetrievalCaseMetrics] = []
        for case in cases:
            results = await self._retriever.retrieve(
                case.query,
                top_k=top_k,
                candidate_k=candidate_k,
            )
            retrieved_ids = [result.chunk.chunk_id for result in results]
            if len(retrieved_ids) != len(set(retrieved_ids)):
                raise RetrievalEvaluationError(
                    "Retriever returned duplicate chunk IDs"
                )
            case_metrics.append(self._measure_case(case, retrieved_ids))

        case_count = len(case_metrics)
        return RetrievalEvaluationReport(
            top_k=top_k,
            case_count=case_count,
            mean_recall_at_k=sum(
                item.recall_at_k for item in case_metrics
            )
            / case_count,
            mean_reciprocal_rank=sum(
                item.reciprocal_rank for item in case_metrics
            )
            / case_count,
            hit_rate_at_k=sum(item.hit_at_k for item in case_metrics) / case_count,
            cases=case_metrics,
        )

    def _measure_case(
        self,
        case: RetrievalCase,
        retrieved_ids: list[str],
    ) -> RetrievalCaseMetrics:
        relevant_retrieved_ids = (
            set(retrieved_ids) & case.relevant_chunk_ids
        )
        first_relevant_rank = next(
            (
                rank
                for rank, chunk_id in enumerate(retrieved_ids, start=1)
                if chunk_id in case.relevant_chunk_ids
            ),
            None,
        )
        reciprocal_rank = (
            0.0 if first_relevant_rank is None else 1 / first_relevant_rank
        )
        return RetrievalCaseMetrics(
            query=case.query,
            relevant_chunk_ids=case.relevant_chunk_ids,
            retrieved_chunk_ids=retrieved_ids,
            relevant_retrieved_ids=relevant_retrieved_ids,
            recall_at_k=(
                len(relevant_retrieved_ids) / len(case.relevant_chunk_ids)
            ),
            reciprocal_rank=reciprocal_rank,
            hit_at_k=bool(relevant_retrieved_ids),
        )
