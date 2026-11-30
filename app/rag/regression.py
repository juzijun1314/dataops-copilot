from enum import StrEnum

from pydantic import BaseModel, Field


class RegressionComparisonError(Exception):
    """Two evaluation snapshots cannot be compared fairly."""


class EvaluationLayer(StrEnum):
    RETRIEVAL = "retrieval"
    ANSWER_SELECTION = "answer_selection"
    ANSWER_QUALITY = "answer_quality"


class RAGMetricScores(BaseModel):
    retrieval_recall: float = Field(ge=0.0, le=1.0)
    mrr: float = Field(ge=0.0, le=1.0)
    hit_rate: float = Field(ge=0.0, le=1.0)
    refusal_accuracy: float = Field(ge=0.0, le=1.0)
    citation_precision: float = Field(ge=0.0, le=1.0)
    citation_recall: float = Field(ge=0.0, le=1.0)
    groundedness: float = Field(ge=0.0, le=1.0)
    correctness: float = Field(ge=0.0, le=1.0)


class EvaluationSnapshot(BaseModel):
    system_version: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    generation_model_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    judge_version: str = Field(min_length=1)
    top_k: int = Field(ge=1)
    scores: RAGMetricScores


class RegressionPolicy(BaseModel):
    maximum_allowed_drop: RAGMetricScores


class MetricComparison(BaseModel):
    metric: str
    layer: EvaluationLayer
    baseline: float
    candidate: float
    change: float
    maximum_allowed_drop: float
    passed: bool


class RegressionReport(BaseModel):
    baseline_version: str
    candidate_version: str
    passed: bool
    failed_metrics: list[str]
    comparisons: list[MetricComparison]


_METRIC_LAYERS = {
    "retrieval_recall": EvaluationLayer.RETRIEVAL,
    "mrr": EvaluationLayer.RETRIEVAL,
    "hit_rate": EvaluationLayer.RETRIEVAL,
    "refusal_accuracy": EvaluationLayer.ANSWER_SELECTION,
    "citation_precision": EvaluationLayer.ANSWER_SELECTION,
    "citation_recall": EvaluationLayer.ANSWER_SELECTION,
    "groundedness": EvaluationLayer.ANSWER_QUALITY,
    "correctness": EvaluationLayer.ANSWER_QUALITY,
}


class RAGRegressionComparator:
    def compare(
        self,
        baseline: EvaluationSnapshot,
        candidate: EvaluationSnapshot,
        policy: RegressionPolicy,
    ) -> RegressionReport:
        self._validate_comparable(baseline, candidate)

        comparisons = [
            self._compare_metric(
                metric,
                getattr(baseline.scores, metric),
                getattr(candidate.scores, metric),
                getattr(policy.maximum_allowed_drop, metric),
            )
            for metric in RAGMetricScores.model_fields
        ]
        failed_metrics = [item.metric for item in comparisons if not item.passed]
        return RegressionReport(
            baseline_version=baseline.system_version,
            candidate_version=candidate.system_version,
            passed=not failed_metrics,
            failed_metrics=failed_metrics,
            comparisons=comparisons,
        )

    def _validate_comparable(
        self,
        baseline: EvaluationSnapshot,
        candidate: EvaluationSnapshot,
    ) -> None:
        incompatible_fields = [
            field
            for field in ("dataset_version", "judge_version", "top_k")
            if getattr(baseline, field) != getattr(candidate, field)
        ]
        if incompatible_fields:
            raise RegressionComparisonError(
                "Evaluation snapshots use different comparison conditions: "
                + ", ".join(incompatible_fields)
            )

    def _compare_metric(
        self,
        metric: str,
        baseline: float,
        candidate: float,
        maximum_allowed_drop: float,
    ) -> MetricComparison:
        change = candidate - baseline
        return MetricComparison(
            metric=metric,
            layer=_METRIC_LAYERS[metric],
            baseline=baseline,
            candidate=candidate,
            change=change,
            maximum_allowed_drop=maximum_allowed_drop,
            # Account for binary floating-point noise at the exact threshold.
            passed=change + 1e-12 >= -maximum_allowed_drop,
        )
