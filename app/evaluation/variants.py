from collections.abc import Iterable

from pydantic import BaseModel, Field, model_validator

from app.evaluation.models import (
    AgentEvaluationCase,
    EvaluationCaseVariantKind,
)


class QuestionVariant(BaseModel):
    variant_id: str = Field(
        min_length=1,
        max_length=30,
        pattern=r"^[a-z0-9-]+$",
    )
    question: str = Field(min_length=1)


class CanonicalCaseVariants(BaseModel):
    canonical_case_id: str = Field(min_length=1, max_length=100)
    variants: list[QuestionVariant] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_variant_ids(self) -> "CanonicalCaseVariants":
        ids = [variant.variant_id for variant in self.variants]
        if len(set(ids)) != len(ids):
            raise ValueError("variant_id must be unique within a canonical case")
        return self


def expand_question_variants(
    canonical_cases: Iterable[AgentEvaluationCase],
    variant_specs: Iterable[CanonicalCaseVariants],
) -> list[AgentEvaluationCase]:
    cases_by_id = {case.case_id: case for case in canonical_cases}
    expanded: list[AgentEvaluationCase] = []
    generated_ids: set[str] = set()

    for spec in variant_specs:
        canonical = cases_by_id.get(spec.canonical_case_id)
        if canonical is None:
            raise ValueError(
                "canonical case was not found: " + spec.canonical_case_id
            )
        for variant in spec.variants:
            case_id = f"{canonical.case_id}--{variant.variant_id}"
            if len(case_id) > 100:
                raise ValueError(f"generated case_id exceeds 100 characters: {case_id}")
            if case_id in generated_ids or case_id in cases_by_id:
                raise ValueError(f"duplicate generated case_id: {case_id}")
            generated_ids.add(case_id)
            expanded.append(
                canonical.model_copy(
                    deep=True,
                    update={
                        "case_id": case_id,
                        "scenario_id": canonical.effective_scenario_id,
                        "variant_kind": EvaluationCaseVariantKind.QUESTION,
                        "question": variant.question,
                        "tags": {*canonical.tags, "question_variant"},
                    },
                )
            )
    return expanded


__all__ = [
    "CanonicalCaseVariants",
    "QuestionVariant",
    "expand_question_variants",
]
