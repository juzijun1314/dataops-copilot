from app.agents.intent import AgentIntent
from app.evaluation.coverage import build_dataset_coverage
from app.evaluation.default_cases import build_core_diagnostic_cases
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.variants import (
    CanonicalCaseVariants,
    QuestionVariant,
    expand_question_variants,
)


def test_core_diagnostic_cases_cover_every_business_root_cause() -> None:
    coverage = build_dataset_coverage(build_core_diagnostic_cases())

    assert coverage.total_cases == 7
    assert coverage.unique_scenario_count == 7
    assert coverage.variant_kind_counts == {"canonical": 7}
    assert coverage.scenario_root_cause_counts == {
        "DATA_SOURCE_ERROR": 1,
        "KAFKA_BACKLOG": 1,
        "PERMISSION_DENIED": 1,
        "RESOURCE_SHORTAGE": 1,
        "SQL_EXECUTION_ERROR": 1,
        "UNKNOWN": 1,
        "UPSTREAM_DELAY": 1,
    }
    assert coverage.conflicting_scenario_root_causes == {}
    assert coverage.missing_required_root_causes == []
    assert coverage.root_cause_counts == {
        "DATA_SOURCE_ERROR": 1,
        "KAFKA_BACKLOG": 1,
        "PERMISSION_DENIED": 1,
        "RESOURCE_SHORTAGE": 1,
        "SQL_EXECUTION_ERROR": 1,
        "UNKNOWN": 1,
        "UPSTREAM_DELAY": 1,
    }
    assert coverage.intent_counts == {
        "diagnose_delay": 5,
        "diagnose_failure": 2,
    }
    assert coverage.tool_call_count_distribution == {2: 2, 3: 1, 4: 4}
    assert coverage.multi_hop_case_count == 2
    assert coverage.forbidden_tool_case_count == 1


def test_coverage_report_exposes_missing_categories() -> None:
    incomplete_cases = [
        AgentEvaluationCase(
            case_id="only-unknown",
            question="What happened?",
            expected_intent=AgentIntent.GENERAL_QUESTION,
            expected_root_cause="UNKNOWN",
        )
    ]

    coverage = build_dataset_coverage(incomplete_cases)

    assert coverage.total_cases == 1
    assert coverage.unique_scenario_count == 1
    assert coverage.cases_per_scenario == {"only-unknown": 1}
    assert coverage.variant_kind_counts == {"canonical": 1}
    assert coverage.scenario_root_cause_counts == {"UNKNOWN": 1}
    assert coverage.conflicting_scenario_root_causes == {}
    assert coverage.root_cause_counts == {"UNKNOWN": 1}
    assert coverage.missing_required_root_causes == [
        "DATA_SOURCE_ERROR",
        "KAFKA_BACKLOG",
        "PERMISSION_DENIED",
        "RESOURCE_SHORTAGE",
        "SQL_EXECUTION_ERROR",
        "UPSTREAM_DELAY",
    ]
    assert coverage.intent_counts == {"general_question": 1}
    assert coverage.tool_call_count_distribution == {0: 1}


def test_question_variants_increase_cases_but_not_scenario_coverage() -> None:
    canonical = build_core_diagnostic_cases()[0]
    variants = expand_question_variants(
        [canonical],
        [
            CanonicalCaseVariants(
                canonical_case_id=canonical.case_id,
                variants=[
                    QuestionVariant(
                        variant_id="colloquial-zh",
                        question="这个任务怎么还没跑完？",
                    ),
                    QuestionVariant(
                        variant_id="indirect-zh",
                        question="帮我看看这个任务是不是有异常。",
                    ),
                ],
            )
        ],
    )

    coverage = build_dataset_coverage([canonical, *variants])

    assert coverage.total_cases == 3
    assert coverage.unique_scenario_count == 1
    assert coverage.cases_per_scenario == {canonical.case_id: 3}
    assert coverage.variant_kind_counts == {
        "canonical": 1,
        "question": 2,
    }
    assert coverage.root_cause_counts == {"UNKNOWN": 3}
    assert coverage.scenario_root_cause_counts == {"UNKNOWN": 1}


def test_coverage_reports_conflicting_labels_within_one_scenario() -> None:
    cases = [
        AgentEvaluationCase(
            case_id="incident-1--wording-a",
            scenario_id="incident-1",
            question="为什么延迟？",
            expected_root_cause="UPSTREAM_DELAY",
        ),
        AgentEvaluationCase(
            case_id="incident-1--wording-b",
            scenario_id="incident-1",
            question="怎么还没完成？",
            expected_root_cause="RESOURCE_SHORTAGE",
        ),
    ]

    coverage = build_dataset_coverage(cases)

    assert coverage.total_cases == 2
    assert coverage.unique_scenario_count == 1
    assert coverage.root_cause_counts == {
        "RESOURCE_SHORTAGE": 1,
        "UPSTREAM_DELAY": 1,
    }
    assert coverage.scenario_root_cause_counts == {}
    assert coverage.conflicting_scenario_root_causes == {
        "incident-1": ["RESOURCE_SHORTAGE", "UPSTREAM_DELAY"]
    }
