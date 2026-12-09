from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from app.agents.loop import AgentTraceEvent
from app.evaluation.evidence import EvidenceEvaluator
from app.evaluation.models import (
    AgentEvaluationCase,
    EvidenceEvaluation,
    IntentEvaluation,
    ToolArgumentEvaluation,
    ToolSelectionEvaluation,
    TrajectoryEvaluation,
)
from app.evaluation.quality import AgentQualityEvaluation, AgentQualityEvaluator
from app.evaluation.tool_arguments import ToolArgumentEvaluator
from app.evaluation.tool_selection import ToolSelectionEvaluator
from app.evaluation.trajectory import TrajectoryEvaluator
from app.evaluation.intent import IntentEvaluator
from app.observability.models import TraceContext
from app.observability.tracing import Tracer


class EvaluationStage(StrEnum):
    INTENT = "intent"
    TOOL_SELECTION = "tool_selection"
    TOOL_ARGUMENTS = "tool_arguments"
    EVIDENCE = "evidence"
    TRAJECTORY = "trajectory"
    ROOT_CAUSE = "root_cause"
    ANSWER_CORRECTNESS = "answer_correctness"
    GROUNDEDNESS = "groundedness"


class StageFailure(BaseModel):
    stage: EvaluationStage
    reason: str = Field(min_length=1)
    primary: bool = False


class FailureAttribution(BaseModel):
    """Causal summary of a failed case, ordered from upstream to downstream."""

    primary_stage: EvaluationStage
    failures: list[StageFailure] = Field(min_length=1)


class AgentCaseEvaluation(BaseModel):
    case_id: str = Field(min_length=1)
    intent: IntentEvaluation
    tool_selection: ToolSelectionEvaluation
    tool_arguments: ToolArgumentEvaluation
    evidence: EvidenceEvaluation
    trajectory: TrajectoryEvaluation
    quality: AgentQualityEvaluation
    failed_stages: list[EvaluationStage]
    failure_attribution: FailureAttribution | None = None
    passed: bool

    @model_validator(mode="before")
    @classmethod
    def default_legacy_intent(cls, value):
        if isinstance(value, dict) and "intent" not in value:
            case_id = value.get("case_id")
            value = {
                **value,
                "intent": {
                    "case_id": case_id,
                    "applicable": False,
                    "expected_intent": None,
                    "actual_intent": None,
                    "confidence": None,
                    "intent_event_count": 0,
                    "invalid_event_count": 0,
                    "passed": None,
                },
            }
        return value


class AgentCaseEvaluator:
    """Run every evaluation layer before applying the overall Case Gate."""

    def __init__(
        self,
        quality_evaluator: AgentQualityEvaluator,
        *,
        tool_selection_evaluator: ToolSelectionEvaluator | None = None,
        tool_argument_evaluator: ToolArgumentEvaluator | None = None,
        evidence_evaluator: EvidenceEvaluator | None = None,
        trajectory_evaluator: TrajectoryEvaluator | None = None,
        intent_evaluator: IntentEvaluator | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._tool_selection = (
            tool_selection_evaluator or ToolSelectionEvaluator()
        )
        self._tool_arguments = tool_argument_evaluator or ToolArgumentEvaluator()
        self._evidence = evidence_evaluator or EvidenceEvaluator()
        self._trajectory = trajectory_evaluator or TrajectoryEvaluator()
        self._intent = intent_evaluator or IntentEvaluator()
        self._quality = quality_evaluator
        self._tracer = tracer

    async def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
        final_answer: str,
        trace_context: TraceContext | None = None,
    ) -> AgentCaseEvaluation:
        if self._tracer is None or trace_context is None:
            return await self._evaluate(case, trace, final_answer)

        async with self._tracer.span(
            "evaluation.case",
            trace_context,
            {"evaluation.case_id": case.case_id},
        ) as scope:
            result = await self._evaluate(
                case,
                trace,
                final_answer,
                trace_context=scope.context,
            )
            scope.set_attributes(
                {
                    "evaluation.passed": result.passed,
                    "evaluation.failed_stages": [
                        stage.value for stage in result.failed_stages
                    ],
                }
            )
            return result

    async def _evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
        final_answer: str,
        trace_context: TraceContext | None = None,
    ) -> AgentCaseEvaluation:
        intent = self._intent.evaluate(case, trace)
        tool_selection = self._tool_selection.evaluate(case, trace)
        tool_arguments = self._tool_arguments.evaluate(case, trace)
        evidence = self._evidence.evaluate(case, trace)
        trajectory = self._trajectory.evaluate(case, trace)

        # Offline evaluation deliberately still runs the Judge after a
        # deterministic failure so every layer has an independent result.
        quality = await self._quality.evaluate(
            case,
            trace,
            final_answer,
            trace_context=trace_context,
        )
        failed_stages = _failed_stages(
            intent=intent,
            tool_selection=tool_selection,
            tool_arguments=tool_arguments,
            evidence=evidence,
            trajectory=trajectory,
            quality=quality,
        )
        failure_attribution = _attribute_failures(
            failed_stages=failed_stages,
            intent=intent,
            tool_selection=tool_selection,
            tool_arguments=tool_arguments,
            evidence=evidence,
            trajectory=trajectory,
            quality=quality,
        )
        return AgentCaseEvaluation(
            case_id=case.case_id,
            intent=intent,
            tool_selection=tool_selection,
            tool_arguments=tool_arguments,
            evidence=evidence,
            trajectory=trajectory,
            quality=quality,
            failed_stages=failed_stages,
            failure_attribution=failure_attribution,
            passed=not failed_stages,
        )


def _failed_stages(
    *,
    intent: IntentEvaluation,
    tool_selection: ToolSelectionEvaluation,
    tool_arguments: ToolArgumentEvaluation,
    evidence: EvidenceEvaluation,
    trajectory: TrajectoryEvaluation,
    quality: AgentQualityEvaluation,
) -> list[EvaluationStage]:
    failed: list[EvaluationStage] = []
    if intent.applicable and intent.passed is False:
        failed.append(EvaluationStage.INTENT)
    if not tool_selection.passed:
        failed.append(EvaluationStage.TOOL_SELECTION)
    if not tool_arguments.passed:
        failed.append(EvaluationStage.TOOL_ARGUMENTS)
    if evidence.applicable and evidence.passed is False:
        failed.append(EvaluationStage.EVIDENCE)
    if not trajectory.passed:
        failed.append(EvaluationStage.TRAJECTORY)
    if not quality.root_cause_passed:
        failed.append(EvaluationStage.ROOT_CAUSE)
    if not quality.answer_correctness_passed:
        failed.append(EvaluationStage.ANSWER_CORRECTNESS)
    if not quality.groundedness_passed:
        failed.append(EvaluationStage.GROUNDEDNESS)
    return failed


def _attribute_failures(
    *,
    failed_stages: list[EvaluationStage],
    intent: IntentEvaluation,
    tool_selection: ToolSelectionEvaluation,
    tool_arguments: ToolArgumentEvaluation,
    evidence: EvidenceEvaluation,
    trajectory: TrajectoryEvaluation,
    quality: AgentQualityEvaluation,
) -> FailureAttribution | None:
    if not failed_stages:
        return None

    reasons: dict[EvaluationStage, str] = {
        EvaluationStage.INTENT: (
            f"expected intent {intent.expected_intent}, got {intent.actual_intent}"
        ),
        EvaluationStage.TOOL_SELECTION: (
            "missing tools=" + repr(tool_selection.missing_tools)
            + ", unexpected tools=" + repr(tool_selection.unexpected_tools)
            + ", forbidden calls=" + repr(tool_selection.forbidden_calls)
        ),
        EvaluationStage.TOOL_ARGUMENTS: (
            "argument mismatches="
            + repr(
                [
                    {
                        "tool": mismatch.tool_name,
                        "argument": mismatch.argument_name,
                        "reason": mismatch.reason,
                    }
                    for mismatch in tool_arguments.mismatches
                ]
            )
        ),
        EvaluationStage.EVIDENCE: (
            "missing evidence=" + repr(evidence.missing_chunk_ids)
            + f", invalid items={evidence.invalid_item_count}"
        ),
        EvaluationStage.TRAJECTORY: (
            f"order_matches={trajectory.order_matches}, "
            f"first_divergence={trajectory.first_divergence_call_number}, "
            f"exceeds_maximum={trajectory.exceeds_maximum_tool_calls}"
        ),
        EvaluationStage.ROOT_CAUSE: (
            "root-cause judge score="
            + str(quality.judgment.root_cause_correctness_score)
        ),
        EvaluationStage.ANSWER_CORRECTNESS: (
            "answer-correctness judge score="
            + str(quality.judgment.answer_correctness_score)
        ),
        EvaluationStage.GROUNDEDNESS: (
            "groundedness judge score="
            + str(quality.judgment.groundedness_score)
        ),
    }
    primary_stage = failed_stages[0]
    return FailureAttribution(
        primary_stage=primary_stage,
        failures=[
            StageFailure(
                stage=stage,
                reason=reasons[stage],
                primary=stage == primary_stage,
            )
            for stage in failed_stages
        ],
    )


__all__ = [
    "AgentCaseEvaluation",
    "AgentCaseEvaluator",
    "EvaluationStage",
    "FailureAttribution",
    "StageFailure",
]
