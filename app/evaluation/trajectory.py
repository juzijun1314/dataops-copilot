import json
from typing import Any

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import (
    AgentEvaluationCase,
    RepeatedToolCall,
    TrajectoryEvidenceReference,
    TrajectoryEvaluation,
    TrajectoryStepDiagnosis,
)


class TrajectoryEvaluator:
    """Require the actual tool-action sequence to match the Golden sequence."""

    def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
    ) -> TrajectoryEvaluation:
        actions = [
            event for event in trace if event.kind is AgentEventKind.ACTION
        ]
        expected_sequence = case.expected_tools
        actual_sequence = [event.name for event in actions]
        order_matches = expected_sequence == actual_sequence
        maximum = case.maximum_tool_calls
        exceeds_maximum = maximum is not None and len(actions) > maximum
        step_diagnoses = _diagnose_steps(
            case.expected_tool_calls,
            actions,
            trace,
        )
        return TrajectoryEvaluation(
            case_id=case.case_id,
            expected_tool_sequence=expected_sequence,
            actual_tool_sequence=actual_sequence,
            order_matches=order_matches,
            first_divergence_call_number=_first_divergence(
                expected_sequence,
                actual_sequence,
            ),
            maximum_tool_calls=maximum,
            exceeds_maximum_tool_calls=exceeds_maximum,
            repeated_calls=_repeated_calls(actions),
            step_diagnoses=step_diagnoses,
            passed=(
                order_matches
                and not exceeds_maximum
                and all(item.status == "passed" for item in step_diagnoses)
            ),
        )


def _diagnose_steps(
    expected_calls,
    actions: list[AgentTraceEvent],
    trace: list[AgentTraceEvent],
) -> list[TrajectoryStepDiagnosis]:
    diagnoses: list[TrajectoryStepDiagnosis] = []
    for index in range(max(len(expected_calls), len(actions))):
        call_number = index + 1
        expected = expected_calls[index] if index < len(expected_calls) else None
        actual = actions[index] if index < len(actions) else None
        evidence = _evidence_after_action(actual, actions, trace)

        if expected is None and actual is not None:
            diagnoses.append(
                TrajectoryStepDiagnosis(
                    call_number=call_number,
                    actual_tool=actual.name,
                    actual_arguments=_arguments(actual),
                    status="failed",
                    failure_type="unexpected_call",
                    reason=f"unexpected extra tool call: {actual.name}",
                    supporting_evidence=evidence,
                )
            )
            continue
        if expected is not None and actual is None:
            diagnoses.append(
                TrajectoryStepDiagnosis(
                    call_number=call_number,
                    expected_tool=expected.name,
                    status="failed",
                    failure_type="missing_call",
                    reason=f"expected tool call was not made: {expected.name}",
                )
            )
            continue
        if expected is None or actual is None:  # guarded above
            continue
        arguments = _arguments(actual)
        if actual.name != expected.name:
            diagnoses.append(
                TrajectoryStepDiagnosis(
                    call_number=call_number,
                    expected_tool=expected.name,
                    actual_tool=actual.name,
                    actual_arguments=arguments,
                    status="failed",
                    failure_type="wrong_tool",
                    reason=(
                        f"expected {expected.name}, but called {actual.name}"
                    ),
                    supporting_evidence=evidence,
                )
            )
            continue
        argument_errors = _argument_errors(expected, arguments)
        diagnoses.append(
            TrajectoryStepDiagnosis(
                call_number=call_number,
                expected_tool=expected.name,
                actual_tool=actual.name,
                actual_arguments=arguments,
                status="failed" if argument_errors else "passed",
                failure_type="argument_mismatch" if argument_errors else None,
                reason=(
                    "; ".join(argument_errors)
                    if argument_errors
                    else f"called expected tool {actual.name} with valid arguments"
                ),
                supporting_evidence=evidence,
            )
        )
    return diagnoses


def _arguments(event: AgentTraceEvent) -> dict[str, Any]:
    value = event.data.get("arguments")
    return value if isinstance(value, dict) else {}


def _argument_errors(expected, actual: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for name, value in expected.required_arguments.items():
        if name not in actual:
            errors.append(f"missing argument {name}")
        elif actual[name] != value:
            errors.append(f"argument {name} expected {value!r}, got {actual[name]!r}")
    for name, expected_range in expected.numeric_ranges.items():
        value = actual.get(name)
        if name not in actual:
            errors.append(f"missing argument {name}")
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"argument {name} must be numeric")
        elif expected_range.minimum is not None and value < expected_range.minimum:
            errors.append(f"argument {name} is below {expected_range.minimum}")
        elif expected_range.maximum is not None and value > expected_range.maximum:
            errors.append(f"argument {name} is above {expected_range.maximum}")
    return errors


def _evidence_after_action(
    action: AgentTraceEvent | None,
    actions: list[AgentTraceEvent],
    trace: list[AgentTraceEvent],
) -> list[TrajectoryEvidenceReference]:
    if action is None:
        return []
    next_action_sequence = next(
        (
            item.sequence
            for item in actions
            if item.sequence > action.sequence
        ),
        None,
    )
    references: list[TrajectoryEvidenceReference] = []
    for event in trace:
        if event.kind is not AgentEventKind.OBSERVATION:
            continue
        if event.sequence <= action.sequence:
            continue
        if next_action_sequence is not None and event.sequence >= next_action_sequence:
            continue
        output = event.data.get("output")
        serialized = json.dumps(output, ensure_ascii=False, sort_keys=True, default=str)
        limit = 1000
        references.append(
            TrajectoryEvidenceReference(
                event_sequence=event.sequence,
                tool_name=event.name,
                output_preview=serialized[:limit],
                truncated=len(serialized) > limit,
            )
        )
    return references


def _first_divergence(
    expected: list[str],
    actual: list[str],
) -> int | None:
    for index in range(max(len(expected), len(actual))):
        if index >= len(expected) or index >= len(actual):
            return index + 1
        if expected[index] != actual[index]:
            return index + 1
    return None


def _repeated_calls(actions: list[AgentTraceEvent]) -> list[RepeatedToolCall]:
    first_call_by_signature: dict[tuple[str, str], int] = {}
    repeated: list[RepeatedToolCall] = []
    for call_number, event in enumerate(actions, start=1):
        signature = (
            event.name,
            _canonical_arguments(event.data.get("arguments")),
        )
        first_call_number = first_call_by_signature.get(signature)
        if first_call_number is None:
            first_call_by_signature[signature] = call_number
            continue
        repeated.append(
            RepeatedToolCall(
                tool_name=event.name,
                first_call_number=first_call_number,
                repeated_call_number=call_number,
            )
        )
    return repeated


def _canonical_arguments(arguments: Any) -> str:
    return json.dumps(arguments, ensure_ascii=False, sort_keys=True, default=str)


__all__ = ["TrajectoryEvaluator"]
