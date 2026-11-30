from app.evaluation.coverage import build_dataset_coverage
from app.evaluation.coverage_policy import (
    CoveragePolicyFailureCode,
    EvaluationCoverageGate,
    EvaluationCoveragePolicy,
)
from app.evaluation.default_cases import build_core_diagnostic_cases
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.variants import (
    CanonicalCaseVariants,
    QuestionVariant,
    expand_question_variants,
)


def test_seed_coverage_passes_a_seed_policy() -> None:
    coverage = build_dataset_coverage(build_core_diagnostic_cases())
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=7,
        minimum_unique_scenarios=7,
        minimum_cases_per_root_cause=1,
        minimum_scenarios_per_root_cause=1,
        minimum_intent_counts={
            "diagnose_delay": 5,
            "diagnose_failure": 2,
        },
        minimum_multi_hop_ratio=0.25,
        minimum_forbidden_tool_ratio=0.1,
    )

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert decision.passed is True
    assert decision.failures == []


def test_seed_coverage_fails_a_hundred_case_policy_with_reasons() -> None:
    coverage = build_dataset_coverage(build_core_diagnostic_cases())
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=100,
        minimum_unique_scenarios=20,
        minimum_cases_per_root_cause=10,
        minimum_scenarios_per_root_cause=3,
        minimum_intent_counts={
            "diagnose_delay": 40,
            "diagnose_failure": 30,
        },
        minimum_multi_hop_ratio=0.25,
        minimum_forbidden_tool_ratio=0.1,
    )

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert decision.passed is False
    failure_codes = [failure.code for failure in decision.failures]
    assert failure_codes.count(
        CoveragePolicyFailureCode.TOTAL_CASES_BELOW_MINIMUM
    ) == 1
    assert failure_codes.count(
        CoveragePolicyFailureCode.UNIQUE_SCENARIOS_BELOW_MINIMUM
    ) == 1
    assert failure_codes.count(
        CoveragePolicyFailureCode.ROOT_CAUSE_COUNT_BELOW_MINIMUM
    ) == 7
    assert failure_codes.count(
        CoveragePolicyFailureCode.ROOT_CAUSE_SCENARIO_COUNT_BELOW_MINIMUM
    ) == 7
    assert failure_codes.count(
        CoveragePolicyFailureCode.INTENT_COUNT_BELOW_MINIMUM
    ) == 2
    assert (
        CoveragePolicyFailureCode.MULTI_HOP_RATIO_BELOW_MINIMUM
        not in failure_codes
    )
    assert (
        CoveragePolicyFailureCode.FORBIDDEN_TOOL_RATIO_BELOW_MINIMUM
        not in failure_codes
    )
    assert decision.failures[0].dimension == "total_cases"
    assert decision.failures[0].actual == 7
    assert decision.failures[0].minimum == 100


def test_empty_dataset_fails_ratio_policies_without_dividing_by_zero() -> None:
    coverage = build_dataset_coverage([])
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=0,
        minimum_cases_per_root_cause=0,
        minimum_multi_hop_ratio=0.1,
        minimum_forbidden_tool_ratio=0.1,
    )

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert decision.passed is False
    assert {failure.dimension for failure in decision.failures} == {
        "multi_hop_ratio",
        "forbidden_tool_ratio",
    }
    assert all(failure.actual == 0.0 for failure in decision.failures)


def test_many_question_variants_cannot_satisfy_scenario_policy() -> None:
    canonical = build_core_diagnostic_cases()[0]
    variants = expand_question_variants(
        [canonical],
        [
            CanonicalCaseVariants(
                canonical_case_id=canonical.case_id,
                variants=[
                    QuestionVariant(
                        variant_id=f"wording-{number}",
                        question=f"同一个事故的第 {number} 种问法",
                    )
                    for number in range(1, 10)
                ],
            )
        ],
    )
    coverage = build_dataset_coverage([canonical, *variants])
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=10,
        minimum_unique_scenarios=2,
        minimum_cases_per_root_cause=0,
    )

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert coverage.total_cases == 10
    assert coverage.unique_scenario_count == 1
    assert decision.passed is False
    assert len(decision.failures) == 1
    assert decision.failures[0].code is (
        CoveragePolicyFailureCode.UNIQUE_SCENARIOS_BELOW_MINIMUM
    )


def test_policy_rejects_conflicting_root_causes_in_one_scenario() -> None:
    coverage = build_dataset_coverage(
        [
            AgentEvaluationCase(
                case_id="same-incident-a",
                scenario_id="same-incident",
                question="问法 A",
                expected_root_cause="UPSTREAM_DELAY",
            ),
            AgentEvaluationCase(
                case_id="same-incident-b",
                scenario_id="same-incident",
                question="问法 B",
                expected_root_cause="UNKNOWN",
            ),
        ]
    )
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=0,
        minimum_cases_per_root_cause=0,
    )

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert decision.passed is False
    assert len(decision.failures) == 1
    assert decision.failures[0].code is (
        CoveragePolicyFailureCode.CONFLICTING_SCENARIO_ROOT_CAUSES
    )
    assert decision.failures[0].dimension == (
        "scenario_root_cause:same-incident"
    )


def test_question_variants_cannot_satisfy_root_cause_scenario_policy() -> None:
    canonical = build_core_diagnostic_cases()[0]
    variants = expand_question_variants(
        [canonical],
        [
            CanonicalCaseVariants(
                canonical_case_id=canonical.case_id,
                variants=[
                    QuestionVariant(
                        variant_id=f"wording-{number}",
                        question=f"UNKNOWN 场景问法 {number}",
                    )
                    for number in range(1, 4)
                ],
            )
        ],
    )
    coverage = build_dataset_coverage([canonical, *variants])
    policy = EvaluationCoveragePolicy(
        minimum_total_cases=0,
        minimum_cases_per_root_cause=0,
        minimum_scenarios_per_root_cause=0,
    )
    policy.minimum_scenarios_per_root_cause = 2

    decision = EvaluationCoverageGate().evaluate(coverage, policy)

    assert coverage.root_cause_counts["UNKNOWN"] == 4
    assert coverage.scenario_root_cause_counts["UNKNOWN"] == 1
    unknown_failure = next(
        failure
        for failure in decision.failures
        if failure.dimension == "root_cause_scenarios:UNKNOWN"
    )
    assert unknown_failure.actual == 1
    assert unknown_failure.minimum == 2
