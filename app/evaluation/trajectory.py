import json
from typing import Any

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import (
    AgentEvaluationCase,
    RepeatedToolCall,
    TrajectoryEvaluation,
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
            passed=order_matches and not exceeds_maximum,
        )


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
