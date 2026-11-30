from collections import Counter
from collections.abc import Iterable

from pydantic import BaseModel, Field

from app.evaluation.models import AgentEvaluationCase


REQUIRED_BUSINESS_ROOT_CAUSES = frozenset(
    {
        "UPSTREAM_DELAY",
        "SQL_EXECUTION_ERROR",
        "RESOURCE_SHORTAGE",
        "KAFKA_BACKLOG",
        "PERMISSION_DENIED",
        "DATA_SOURCE_ERROR",
        "UNKNOWN",
    }
)


class EvaluationDatasetCoverage(BaseModel):
    total_cases: int = Field(ge=0)
    unique_scenario_count: int = Field(ge=0)
    cases_per_scenario: dict[str, int]
    variant_kind_counts: dict[str, int]
    scenario_root_cause_counts: dict[str, int]
    conflicting_scenario_root_causes: dict[str, list[str]]
    root_cause_counts: dict[str, int]
    missing_required_root_causes: list[str]
    intent_counts: dict[str, int]
    tool_call_count_distribution: dict[int, int]
    multi_hop_case_count: int = Field(ge=0)
    forbidden_tool_case_count: int = Field(ge=0)


def build_dataset_coverage(
    cases: Iterable[AgentEvaluationCase],
    *,
    required_root_causes: frozenset[str] = REQUIRED_BUSINESS_ROOT_CAUSES,
) -> EvaluationDatasetCoverage:
    case_list = list(cases)
    root_causes = Counter(
        case.expected_root_cause
        for case in case_list
        if case.expected_root_cause is not None
    )
    intents = Counter(
        case.expected_intent.value
        for case in case_list
        if case.expected_intent is not None
    )
    tool_call_counts = Counter(
        len(case.expected_tool_calls) for case in case_list
    )
    scenarios = Counter(case.effective_scenario_id for case in case_list)
    variant_kinds = Counter(case.variant_kind.value for case in case_list)
    root_causes_by_scenario: dict[str, set[str]] = {}
    for case in case_list:
        if case.expected_root_cause is None:
            continue
        root_causes_by_scenario.setdefault(
            case.effective_scenario_id,
            set(),
        ).add(case.expected_root_cause)
    conflicting_scenario_root_causes = {
        scenario_id: sorted(labels)
        for scenario_id, labels in sorted(root_causes_by_scenario.items())
        if len(labels) > 1
    }
    scenario_root_causes = Counter(
        next(iter(labels))
        for scenario_id, labels in root_causes_by_scenario.items()
        if scenario_id not in conflicting_scenario_root_causes
    )
    return EvaluationDatasetCoverage(
        total_cases=len(case_list),
        unique_scenario_count=len(scenarios),
        cases_per_scenario=dict(sorted(scenarios.items())),
        variant_kind_counts=dict(sorted(variant_kinds.items())),
        scenario_root_cause_counts=dict(sorted(scenario_root_causes.items())),
        conflicting_scenario_root_causes=(
            conflicting_scenario_root_causes
        ),
        root_cause_counts=dict(sorted(root_causes.items())),
        missing_required_root_causes=sorted(
            required_root_causes - set(root_causes)
        ),
        intent_counts=dict(sorted(intents.items())),
        tool_call_count_distribution=dict(sorted(tool_call_counts.items())),
        multi_hop_case_count=sum(
            "multi_hop" in case.tags for case in case_list
        ),
        forbidden_tool_case_count=sum(
            bool(case.forbidden_tools) for case in case_list
        ),
    )


__all__ = [
    "EvaluationDatasetCoverage",
    "REQUIRED_BUSINESS_ROOT_CAUSES",
    "build_dataset_coverage",
]
