from collections import Counter
from decimal import Decimal
from math import ceil
from uuid import UUID

from pydantic import BaseModel, Field

from app.evaluation.results import EvaluationCaseResultRepository
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunRepository,
    EvaluationRunStatus,
    TokenPricingSnapshot,
)


class EvaluationRunReport(BaseModel):
    run_id: UUID
    status: EvaluationRunStatus
    total_cases: int = Field(ge=1)
    evaluated_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    error_cases: int = Field(ge=0)
    cancelled_cases: int = Field(ge=0)
    active_cases: int = Field(ge=0)
    execution_coverage: float = Field(ge=0.0, le=1.0)
    pass_rate_on_evaluated: float | None = Field(default=None, ge=0.0, le=1.0)
    strict_pass_rate: float = Field(ge=0.0, le=1.0)
    failed_stage_counts: dict[str, int]
    primary_failure_stage_counts: dict[str, int]
    total_agent_tokens: int = Field(ge=0)
    average_agent_tokens: float | None = Field(default=None, ge=0)
    agent_usage_sample_count: int = Field(ge=0)
    total_agent_input_tokens: int = Field(ge=0)
    total_agent_output_tokens: int = Field(ge=0)
    judge_usage_sample_count: int = Field(ge=0)
    total_judge_input_tokens: int = Field(ge=0)
    total_judge_output_tokens: int = Field(ge=0)
    pricing_currency: str | None = None
    total_agent_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    total_judge_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    total_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    performance_sample_count: int = Field(ge=0)
    average_agent_duration_ms: float | None = Field(default=None, ge=0)
    p95_agent_duration_ms: float | None = Field(default=None, ge=0)
    average_evaluation_duration_ms: float | None = Field(default=None, ge=0)
    p95_evaluation_duration_ms: float | None = Field(default=None, ge=0)
    average_case_duration_ms: float | None = Field(default=None, ge=0)
    p95_case_duration_ms: float | None = Field(default=None, ge=0)


class EvaluationRunReportService:
    def __init__(
        self,
        run_repository: EvaluationRunRepository,
        result_repository: EvaluationCaseResultRepository,
    ) -> None:
        self._run_repository = run_repository
        self._result_repository = result_repository

    def get_report(self, run_id: UUID) -> EvaluationRunReport:
        started = self._run_repository.get_run(run_id)
        if started is None:
            raise ValueError(f"evaluation run was not found: {run_id}")
        results = self._result_repository.list_by_run(run_id)
        case_keys = {case_run.case_key for case_run in started.case_runs}
        result_keys = {result.case_key for result in results}
        if not result_keys <= case_keys:
            raise ValueError("evaluation results contain cases outside the run")
        if any(
            result.dataset_version_id != started.run.dataset_version_id
            for result in results
        ):
            raise ValueError("evaluation result dataset version does not match run")

        total = len(started.case_runs)
        evaluated = len(results)
        passed = sum(result.evaluation.passed for result in results)
        failed = evaluated - passed
        statuses = [case_run.status for case_run in started.case_runs]
        error = statuses.count(EvaluationCaseRunStatus.ERROR)
        cancelled = statuses.count(EvaluationCaseRunStatus.CANCELLED)
        active = sum(
            status
            in {
                EvaluationCaseRunStatus.PENDING,
                EvaluationCaseRunStatus.QUEUED,
                EvaluationCaseRunStatus.RUNNING,
                EvaluationCaseRunStatus.RETRYING,
            }
            for status in statuses
        )
        failed_stages = Counter(
            stage.value
            for result in results
            for stage in result.evaluation.failed_stages
        )
        primary_failure_stages = Counter(
            attribution.primary_stage.value
            for result in results
            if (attribution := result.evaluation.failure_attribution) is not None
        )
        total_agent_tokens = sum(
            result.agent_result.total_tokens for result in results
        )
        agent_usages = [
            result.agent_result.usage
            for result in results
            if result.agent_result.usage is not None
        ]
        judge_usages = [
            result.evaluation.quality.judge_usage
            for result in results
            if result.evaluation.quality.judge_usage is not None
        ]
        total_agent_input_tokens = sum(
            usage.input_tokens for usage in agent_usages
        )
        total_agent_output_tokens = sum(
            usage.output_tokens for usage in agent_usages
        )
        total_judge_input_tokens = sum(
            usage.input_tokens for usage in judge_usages
        )
        total_judge_output_tokens = sum(
            usage.output_tokens for usage in judge_usages
        )
        config = started.run.config
        agent_cost = _complete_cost(
            evaluated=evaluated,
            usage_count=len(agent_usages),
            input_tokens=total_agent_input_tokens,
            output_tokens=total_agent_output_tokens,
            pricing=config.agent_pricing_snapshot,
        )
        judge_cost = _complete_cost(
            evaluated=evaluated,
            usage_count=len(judge_usages),
            input_tokens=total_judge_input_tokens,
            output_tokens=total_judge_output_tokens,
            pricing=config.judge_pricing_snapshot,
        )
        performances = [
            result.performance
            for result in results
            if result.performance is not None
        ]
        agent_durations = [item.agent_duration_ms for item in performances]
        evaluation_durations = [
            item.evaluation_duration_ms for item in performances
        ]
        case_durations = [item.total_duration_ms for item in performances]
        return EvaluationRunReport(
            run_id=run_id,
            status=started.run.status,
            total_cases=total,
            evaluated_cases=evaluated,
            passed_cases=passed,
            failed_cases=failed,
            error_cases=error,
            cancelled_cases=cancelled,
            active_cases=active,
            execution_coverage=evaluated / total,
            pass_rate_on_evaluated=(passed / evaluated if evaluated else None),
            strict_pass_rate=passed / total,
            failed_stage_counts=dict(sorted(failed_stages.items())),
            primary_failure_stage_counts=dict(
                sorted(primary_failure_stages.items())
            ),
            total_agent_tokens=total_agent_tokens,
            average_agent_tokens=(
                total_agent_tokens / evaluated if evaluated else None
            ),
            agent_usage_sample_count=len(agent_usages),
            total_agent_input_tokens=total_agent_input_tokens,
            total_agent_output_tokens=total_agent_output_tokens,
            judge_usage_sample_count=len(judge_usages),
            total_judge_input_tokens=total_judge_input_tokens,
            total_judge_output_tokens=total_judge_output_tokens,
            pricing_currency=config.pricing_currency,
            total_agent_cost=agent_cost,
            total_judge_cost=judge_cost,
            total_cost=(
                agent_cost + judge_cost
                if agent_cost is not None and judge_cost is not None
                else None
            ),
            performance_sample_count=len(performances),
            average_agent_duration_ms=_average(agent_durations),
            p95_agent_duration_ms=_percentile95(agent_durations),
            average_evaluation_duration_ms=_average(evaluation_durations),
            p95_evaluation_duration_ms=_percentile95(evaluation_durations),
            average_case_duration_ms=_average(case_durations),
            p95_case_duration_ms=_percentile95(case_durations),
        )


def _average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _percentile95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    # Nearest-rank percentile: for small evaluation sets this returns an
    # observed latency rather than inventing an interpolated measurement.
    return ordered[ceil(0.95 * len(ordered)) - 1]


def _complete_cost(
    *,
    evaluated: int,
    usage_count: int,
    input_tokens: int,
    output_tokens: int,
    pricing: TokenPricingSnapshot | None,
) -> Decimal | None:
    if pricing is None or evaluated == 0 or usage_count != evaluated:
        return None
    one_million = Decimal(1_000_000)
    return (
        Decimal(input_tokens) * pricing.input_per_million_tokens
        + Decimal(output_tokens) * pricing.output_per_million_tokens
    ) / one_million


__all__ = ["EvaluationRunReport", "EvaluationRunReportService"]
