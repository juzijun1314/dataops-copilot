from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.agents.intent import AgentIntent


class NumericRange(BaseModel):
    minimum: float | None = None
    maximum: float | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> "NumericRange":
        if self.minimum is None and self.maximum is None:
            raise ValueError("numeric range requires at least one bound")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ValueError("numeric range minimum must not exceed maximum")
        return self


class ExpectedToolCall(BaseModel):
    name: str = Field(min_length=1)
    required_arguments: dict[str, Any] = Field(default_factory=dict)
    numeric_ranges: dict[str, NumericRange] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_argument_rules(self) -> "ExpectedToolCall":
        overlap = set(self.required_arguments) & set(self.numeric_ranges)
        if overlap:
            raise ValueError(
                "arguments cannot have both exact and range rules: "
                + ", ".join(sorted(overlap))
            )
        return self


class EvaluationCaseVariantKind(StrEnum):
    CANONICAL = "canonical"
    QUESTION = "question"
    CONTEXT = "context"


class AgentEvaluationCase(BaseModel):
    """One versioned Golden Case describing expected Agent behaviour."""

    case_id: str = Field(min_length=1, max_length=100)
    scenario_id: str | None = Field(default=None, min_length=1, max_length=100)
    variant_kind: EvaluationCaseVariantKind = (
        EvaluationCaseVariantKind.CANONICAL
    )
    question: str = Field(min_length=1)
    expected_intent: AgentIntent | None = None
    expected_tool_calls: list[ExpectedToolCall] = Field(default_factory=list)
    maximum_tool_calls: int | None = Field(default=None, ge=0)
    forbidden_tools: set[str] = Field(default_factory=set)
    expected_evidence_chunk_ids: set[str] = Field(default_factory=set)
    expected_root_cause: str | None = Field(default=None, min_length=1)
    reference_answer: str | None = Field(default=None, min_length=1)
    tags: set[str] = Field(default_factory=set)

    @model_validator(mode="after")
    def validate_tool_expectations(self) -> "AgentEvaluationCase":
        if any(name == "" for name in self.forbidden_tools):
            raise ValueError("forbidden tool names must not be empty")
        overlap = {
            call.name for call in self.expected_tool_calls
        } & self.forbidden_tools
        if overlap:
            raise ValueError(
                "tools cannot be both expected and forbidden: "
                + ", ".join(sorted(overlap))
            )
        if (
            self.maximum_tool_calls is not None
            and len(self.expected_tool_calls) > self.maximum_tool_calls
        ):
            raise ValueError(
                "expected tool calls must not exceed maximum_tool_calls"
            )
        return self

    @property
    def expected_tools(self) -> list[str]:
        return [call.name for call in self.expected_tool_calls]

    @property
    def effective_scenario_id(self) -> str:
        """Keep historical cases valid while giving variants a stable family ID."""

        return self.scenario_id or self.case_id


class ToolSelectionEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    expected_tools: list[str]
    actual_tools: list[str]
    missing_tools: list[str]
    unexpected_tools: list[str]
    forbidden_calls: list[str]
    passed: bool


class IntentEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    applicable: bool
    expected_intent: AgentIntent | None
    actual_intent: AgentIntent | None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    intent_event_count: int = Field(ge=0)
    invalid_event_count: int = Field(ge=0)
    passed: bool | None = None


class ToolArgumentMismatch(BaseModel):
    expected_call_number: int = Field(ge=1)
    tool_name: str = Field(min_length=1)
    argument_name: str | None = None
    reason: Literal[
        "missing_call",
        "invalid_arguments",
        "missing_argument",
        "not_equal",
        "not_numeric",
        "out_of_range",
    ]
    expected: Any = None
    actual: Any = None


class ToolArgumentEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    evaluated_call_count: int = Field(ge=0)
    mismatches: list[ToolArgumentMismatch]
    passed: bool


class EvidenceEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    applicable: bool
    expected_chunk_ids: list[str]
    actual_chunk_ids: list[str]
    matched_chunk_ids: list[str]
    missing_chunk_ids: list[str]
    unexpected_chunk_ids: list[str]
    duplicate_chunk_ids: list[str]
    invalid_item_count: int = Field(ge=0)
    precision: float | None = Field(default=None, ge=0.0, le=1.0)
    recall: float | None = Field(default=None, ge=0.0, le=1.0)
    passed: bool | None = None


class RepeatedToolCall(BaseModel):
    tool_name: str = Field(min_length=1)
    first_call_number: int = Field(ge=1)
    repeated_call_number: int = Field(ge=1)


class TrajectoryEvidenceReference(BaseModel):
    event_sequence: int = Field(ge=1)
    tool_name: str = Field(min_length=1)
    output_preview: str
    truncated: bool = False


class TrajectoryStepDiagnosis(BaseModel):
    call_number: int = Field(ge=1)
    expected_tool: str | None = None
    actual_tool: str | None = None
    actual_arguments: dict[str, Any] | None = None
    status: Literal["passed", "failed"]
    failure_type: Literal[
        "missing_call",
        "unexpected_call",
        "wrong_tool",
        "argument_mismatch",
    ] | None = None
    reason: str = Field(min_length=1)
    supporting_evidence: list[TrajectoryEvidenceReference] = Field(
        default_factory=list
    )


class TrajectoryEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    expected_tool_sequence: list[str]
    actual_tool_sequence: list[str]
    order_matches: bool
    first_divergence_call_number: int | None = Field(default=None, ge=1)
    maximum_tool_calls: int | None = Field(default=None, ge=0)
    exceeds_maximum_tool_calls: bool
    repeated_calls: list[RepeatedToolCall]
    step_diagnoses: list[TrajectoryStepDiagnosis] = Field(default_factory=list)
    passed: bool


__all__ = [
    "AgentEvaluationCase",
    "EvaluationCaseVariantKind",
    "IntentEvaluation",
    "ExpectedToolCall",
    "EvidenceEvaluation",
    "NumericRange",
    "RepeatedToolCall",
    "ToolArgumentEvaluation",
    "ToolArgumentMismatch",
    "ToolSelectionEvaluation",
    "TrajectoryEvidenceReference",
    "TrajectoryEvaluation",
    "TrajectoryStepDiagnosis",
]
