from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.evaluation.case_evaluator import AgentCaseEvaluation


class EvaluationCaseResultConflictError(Exception):
    def __init__(self, run_id: UUID, case_key: str) -> None:
        super().__init__(
            "evaluation result belongs to a different task or dataset version: "
            f"{run_id}/{case_key}"
        )


class EvaluationCasePerformance(BaseModel):
    agent_duration_ms: float = Field(ge=0)
    evaluation_duration_ms: float = Field(ge=0)
    total_duration_ms: float = Field(ge=0)


class EvaluationCaseResult(BaseModel):
    """The evaluation verdict, separate from the Task execution result."""

    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    dataset_version_id: UUID
    case_key: str = Field(min_length=1, max_length=100)
    task_id: UUID
    agent_result: LangGraphAgentRunResult
    evaluation: AgentCaseEvaluation
    performance: EvaluationCasePerformance | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class EvaluationCaseResultRepository(Protocol):
    def save(self, result: EvaluationCaseResult) -> None: ...

    def get(
        self,
        run_id: UUID,
        case_key: str,
    ) -> EvaluationCaseResult | None: ...

    def list_by_run(self, run_id: UUID) -> list[EvaluationCaseResult]: ...


class InMemoryEvaluationCaseResultRepository:
    def __init__(self) -> None:
        self._results: dict[tuple[UUID, str], EvaluationCaseResult] = {}

    def save(self, result: EvaluationCaseResult) -> None:
        self._results[(result.run_id, result.case_key)] = result.model_copy(
            deep=True
        )

    def get(
        self,
        run_id: UUID,
        case_key: str,
    ) -> EvaluationCaseResult | None:
        result = self._results.get((run_id, case_key))
        return None if result is None else result.model_copy(deep=True)

    def list_by_run(self, run_id: UUID) -> list[EvaluationCaseResult]:
        return [
            result.model_copy(deep=True)
            for (stored_run_id, _), result in self._results.items()
            if stored_run_id == run_id
        ]


__all__ = [
    "EvaluationCaseResult",
    "EvaluationCasePerformance",
    "EvaluationCaseResultConflictError",
    "EvaluationCaseResultRepository",
    "InMemoryEvaluationCaseResultRepository",
]
