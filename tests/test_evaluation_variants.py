import pytest
from pydantic import ValidationError

from app.evaluation.default_cases import build_core_diagnostic_cases
from app.evaluation.models import EvaluationCaseVariantKind
from app.evaluation.variants import (
    CanonicalCaseVariants,
    QuestionVariant,
    expand_question_variants,
)


def test_question_variants_change_only_language_and_metadata() -> None:
    canonical = next(
        case
        for case in build_core_diagnostic_cases()
        if case.case_id == "sql-execution-error-missing-column-001"
    )
    variants = expand_question_variants(
        [canonical],
        [
            CanonicalCaseVariants(
                canonical_case_id=canonical.case_id,
                variants=[
                    QuestionVariant(
                        variant_id="colloquial-zh",
                        question="今天的收入表怎么挂了？",
                    ),
                    QuestionVariant(
                        variant_id="indirect-zh",
                        question="帮我看看 daily-revenue 为什么没产出结果。",
                    ),
                ],
            )
        ],
    )

    assert [case.case_id for case in variants] == [
        "sql-execution-error-missing-column-001--colloquial-zh",
        "sql-execution-error-missing-column-001--indirect-zh",
    ]
    assert [case.question for case in variants] == [
        "今天的收入表怎么挂了？",
        "帮我看看 daily-revenue 为什么没产出结果。",
    ]
    for variant in variants:
        assert variant.scenario_id == canonical.case_id
        assert variant.variant_kind is EvaluationCaseVariantKind.QUESTION
        assert variant.expected_intent == canonical.expected_intent
        assert variant.expected_tool_calls == canonical.expected_tool_calls
        assert variant.maximum_tool_calls == canonical.maximum_tool_calls
        assert variant.forbidden_tools == canonical.forbidden_tools
        assert variant.expected_root_cause == canonical.expected_root_cause
        assert variant.reference_answer == canonical.reference_answer
        assert variant.tags == {*canonical.tags, "question_variant"}

    variants[0].expected_tool_calls[0].required_arguments["task_id"] = "changed"
    assert canonical.expected_tool_calls[0].required_arguments["task_id"] == (
        "daily-revenue"
    )


def test_variant_expansion_rejects_an_unknown_canonical_case() -> None:
    with pytest.raises(ValueError, match="canonical case was not found"):
        expand_question_variants(
            [],
            [
                CanonicalCaseVariants(
                    canonical_case_id="missing",
                    variants=[
                        QuestionVariant(
                            variant_id="plain-zh",
                            question="发生了什么？",
                        )
                    ],
                )
            ],
        )


def test_variant_spec_rejects_duplicate_or_unsafe_ids() -> None:
    with pytest.raises(ValidationError, match="variant_id must be unique"):
        CanonicalCaseVariants(
            canonical_case_id="case-1",
            variants=[
                QuestionVariant(variant_id="same", question="问题一"),
                QuestionVariant(variant_id="same", question="问题二"),
            ],
        )

    with pytest.raises(ValidationError):
        QuestionVariant(variant_id="../../unsafe", question="问题")
