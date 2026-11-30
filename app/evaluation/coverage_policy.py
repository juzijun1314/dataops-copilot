from enum import StrEnum

from pydantic import BaseModel, Field

from app.evaluation.coverage import (
    EvaluationDatasetCoverage,
    REQUIRED_BUSINESS_ROOT_CAUSES,
)


class CoveragePolicyFailureCode(StrEnum):
    TOTAL_CASES_BELOW_MINIMUM = "TOTAL_CASES_BELOW_MINIMUM"
    UNIQUE_SCENARIOS_BELOW_MINIMUM = "UNIQUE_SCENARIOS_BELOW_MINIMUM"
    CONFLICTING_SCENARIO_ROOT_CAUSES = "CONFLICTING_SCENARIO_ROOT_CAUSES"
    ROOT_CAUSE_COUNT_BELOW_MINIMUM = "ROOT_CAUSE_COUNT_BELOW_MINIMUM"
    ROOT_CAUSE_SCENARIO_COUNT_BELOW_MINIMUM = (
        "ROOT_CAUSE_SCENARIO_COUNT_BELOW_MINIMUM"
    )
    INTENT_COUNT_BELOW_MINIMUM = "INTENT_COUNT_BELOW_MINIMUM"
    MULTI_HOP_RATIO_BELOW_MINIMUM = "MULTI_HOP_RATIO_BELOW_MINIMUM"
    FORBIDDEN_TOOL_RATIO_BELOW_MINIMUM = (
        "FORBIDDEN_TOOL_RATIO_BELOW_MINIMUM"
    )


class EvaluationCoveragePolicy(BaseModel):
    minimum_total_cases: int = Field(ge=0)
    minimum_unique_scenarios: int = Field(default=0, ge=0)
    minimum_cases_per_root_cause: int = Field(ge=0)
    minimum_scenarios_per_root_cause: int = Field(default=0, ge=0)
    minimum_intent_counts: dict[str, int] = Field(default_factory=dict)
    minimum_multi_hop_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    minimum_forbidden_tool_ratio: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
    )


class CoveragePolicyFailure(BaseModel):
    code: CoveragePolicyFailureCode
    dimension: str = Field(min_length=1)
    actual: int | float = Field(ge=0)
    minimum: int | float = Field(ge=0)


class CoveragePolicyDecision(BaseModel):
    passed: bool
    failures: list[CoveragePolicyFailure]


class EvaluationCoverageGate:
    def evaluate(
        self,
        coverage: EvaluationDatasetCoverage,
        policy: EvaluationCoveragePolicy,
    ) -> CoveragePolicyDecision:
        failures: list[CoveragePolicyFailure] = []
        if coverage.total_cases < policy.minimum_total_cases:
            failures.append(
                CoveragePolicyFailure(
                    code=(
                        CoveragePolicyFailureCode.TOTAL_CASES_BELOW_MINIMUM
                    ),
                    dimension="total_cases",
                    actual=coverage.total_cases,
                    minimum=policy.minimum_total_cases,
                )
            )

        if coverage.unique_scenario_count < policy.minimum_unique_scenarios:
            failures.append(
                CoveragePolicyFailure(
                    code=(
                        CoveragePolicyFailureCode
                        .UNIQUE_SCENARIOS_BELOW_MINIMUM
                    ),
                    dimension="unique_scenarios",
                    actual=coverage.unique_scenario_count,
                    minimum=policy.minimum_unique_scenarios,
                )
            )

        for scenario_id, labels in sorted(
            coverage.conflicting_scenario_root_causes.items()
        ):
            failures.append(
                CoveragePolicyFailure(
                    code=(
                        CoveragePolicyFailureCode
                        .CONFLICTING_SCENARIO_ROOT_CAUSES
                    ),
                    dimension=f"scenario_root_cause:{scenario_id}",
                    actual=len(labels),
                    minimum=1,
                )
            )

        for root_cause in sorted(REQUIRED_BUSINESS_ROOT_CAUSES):
            actual = coverage.root_cause_counts.get(root_cause, 0)
            if actual < policy.minimum_cases_per_root_cause:
                failures.append(
                    CoveragePolicyFailure(
                        code=(
                            CoveragePolicyFailureCode
                            .ROOT_CAUSE_COUNT_BELOW_MINIMUM
                        ),
                        dimension=f"root_cause:{root_cause}",
                        actual=actual,
                        minimum=policy.minimum_cases_per_root_cause,
                    )
                )

            scenario_actual = coverage.scenario_root_cause_counts.get(
                root_cause,
                0,
            )
            if scenario_actual < policy.minimum_scenarios_per_root_cause:
                failures.append(
                    CoveragePolicyFailure(
                        code=(
                            CoveragePolicyFailureCode
                            .ROOT_CAUSE_SCENARIO_COUNT_BELOW_MINIMUM
                        ),
                        dimension=f"root_cause_scenarios:{root_cause}",
                        actual=scenario_actual,
                        minimum=policy.minimum_scenarios_per_root_cause,
                    )
                )

        for intent, minimum in sorted(policy.minimum_intent_counts.items()):
            actual = coverage.intent_counts.get(intent, 0)
            if actual < minimum:
                failures.append(
                    CoveragePolicyFailure(
                        code=(
                            CoveragePolicyFailureCode
                            .INTENT_COUNT_BELOW_MINIMUM
                        ),
                        dimension=f"intent:{intent}",
                        actual=actual,
                        minimum=minimum,
                    )
                )

        multi_hop_ratio = _ratio(
            coverage.multi_hop_case_count,
            coverage.total_cases,
        )
        if multi_hop_ratio < policy.minimum_multi_hop_ratio:
            failures.append(
                CoveragePolicyFailure(
                    code=(
                        CoveragePolicyFailureCode
                        .MULTI_HOP_RATIO_BELOW_MINIMUM
                    ),
                    dimension="multi_hop_ratio",
                    actual=multi_hop_ratio,
                    minimum=policy.minimum_multi_hop_ratio,
                )
            )

        forbidden_tool_ratio = _ratio(
            coverage.forbidden_tool_case_count,
            coverage.total_cases,
        )
        if forbidden_tool_ratio < policy.minimum_forbidden_tool_ratio:
            failures.append(
                CoveragePolicyFailure(
                    code=(
                        CoveragePolicyFailureCode
                        .FORBIDDEN_TOOL_RATIO_BELOW_MINIMUM
                    ),
                    dimension="forbidden_tool_ratio",
                    actual=forbidden_tool_ratio,
                    minimum=policy.minimum_forbidden_tool_ratio,
                )
            )

        return CoveragePolicyDecision(
            passed=not failures,
            failures=failures,
        )


def _ratio(count: int, total: int) -> float:
    return count / total if total else 0.0


__all__ = [
    "CoveragePolicyDecision",
    "CoveragePolicyFailure",
    "CoveragePolicyFailureCode",
    "EvaluationCoverageGate",
    "EvaluationCoveragePolicy",
]
