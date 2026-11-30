from uuid import UUID

from pydantic import BaseModel, Field

from app.evaluation.comparison import EvaluationRunComparison
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.reporting import EvaluationRunReport
from app.evaluation.results import EvaluationCaseResult
from app.evaluation.runs import EvaluationRunConfig
from app.evaluation.gates import (
    ReleaseGateDecision,
    ReleaseGatePolicy,
)


class CompareEvaluationRunsRequest(BaseModel):
    baseline_run_id: UUID
    candidate_run_id: UUID
    gate_policy: ReleaseGatePolicy


class CompareEvaluationRunsResponse(BaseModel):
    comparison: EvaluationRunComparison
    gate: ReleaseGateDecision


class CreateEvaluationDatasetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    cases: list[AgentEvaluationCase] = Field(min_length=1)


class CreateEvaluationRunRequest(BaseModel):
    dataset_version_id: UUID
    config: EvaluationRunConfig


class EvaluationRunResultsResponse(BaseModel):
    report: EvaluationRunReport
    results: list[EvaluationCaseResult]


__all__ = [
    "CompareEvaluationRunsRequest",
    "CompareEvaluationRunsResponse",
    "CreateEvaluationDatasetRequest",
    "CreateEvaluationRunRequest",
    "EvaluationRunResultsResponse",
]
