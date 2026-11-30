from enum import StrEnum

from pydantic import BaseModel, Field

from app.evaluation.comparison import EvaluationRunComparison


class ReleaseGateFailureCode(StrEnum):
    STRICT_PASS_RATE_BELOW_MINIMUM = "STRICT_PASS_RATE_BELOW_MINIMUM"
    EXECUTION_COVERAGE_BELOW_MINIMUM = "EXECUTION_COVERAGE_BELOW_MINIMUM"
    TOO_MANY_QUALITY_REGRESSIONS = "TOO_MANY_QUALITY_REGRESSIONS"
    EXECUTION_ERRORS_NOT_ALLOWED = "EXECUTION_ERRORS_NOT_ALLOWED"


class ReleaseGatePolicy(BaseModel):
    minimum_strict_pass_rate: float = Field(ge=0.0, le=1.0)
    minimum_execution_coverage: float = Field(ge=0.0, le=1.0)
    maximum_quality_regressions: int = Field(ge=0)
    allow_execution_errors: bool


class ReleaseGateFailure(BaseModel):
    code: ReleaseGateFailureCode
    message: str


class ReleaseGateDecision(BaseModel):
    policy: ReleaseGatePolicy
    release_gate_passed: bool
    failures: list[ReleaseGateFailure]


class ReleaseGate:
    def evaluate(
        self,
        comparison: EvaluationRunComparison,
        policy: ReleaseGatePolicy,
    ) -> ReleaseGateDecision:
        report = comparison.candidate_report
        failures: list[ReleaseGateFailure] = []
        if report.strict_pass_rate < policy.minimum_strict_pass_rate:
            failures.append(
                ReleaseGateFailure(
                    code=(
                        ReleaseGateFailureCode.STRICT_PASS_RATE_BELOW_MINIMUM
                    ),
                    message=(
                        f"strict pass rate {report.strict_pass_rate:.4f} is below "
                        f"minimum {policy.minimum_strict_pass_rate:.4f}"
                    ),
                )
            )
        if report.execution_coverage < policy.minimum_execution_coverage:
            failures.append(
                ReleaseGateFailure(
                    code=(
                        ReleaseGateFailureCode.EXECUTION_COVERAGE_BELOW_MINIMUM
                    ),
                    message=(
                        f"execution coverage {report.execution_coverage:.4f} is "
                        f"below minimum {policy.minimum_execution_coverage:.4f}"
                    ),
                )
            )
        regression_count = len(comparison.quality_regressions)
        if regression_count > policy.maximum_quality_regressions:
            failures.append(
                ReleaseGateFailure(
                    code=ReleaseGateFailureCode.TOO_MANY_QUALITY_REGRESSIONS,
                    message=(
                        f"quality regressions {regression_count} exceed maximum "
                        f"{policy.maximum_quality_regressions}"
                    ),
                )
            )
        execution_error_count = report.error_cases + report.cancelled_cases
        if not policy.allow_execution_errors and execution_error_count:
            failures.append(
                ReleaseGateFailure(
                    code=ReleaseGateFailureCode.EXECUTION_ERRORS_NOT_ALLOWED,
                    message=(
                        f"candidate run contains {execution_error_count} "
                        "execution errors or cancellations"
                    ),
                )
            )
        return ReleaseGateDecision(
            policy=policy,
            release_gate_passed=not failures,
            failures=failures,
        )


__all__ = [
    "ReleaseGate",
    "ReleaseGateDecision",
    "ReleaseGateFailure",
    "ReleaseGateFailureCode",
    "ReleaseGatePolicy",
]
