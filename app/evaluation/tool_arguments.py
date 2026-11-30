from collections import defaultdict, deque
from typing import Any

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import (
    AgentEvaluationCase,
    ExpectedToolCall,
    ToolArgumentEvaluation,
    ToolArgumentMismatch,
)


class ToolArgumentEvaluator:
    """Apply deterministic exact and numeric-range rules to tool arguments."""

    def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
    ) -> ToolArgumentEvaluation:
        actual_by_name: dict[str, deque[AgentTraceEvent]] = defaultdict(deque)
        for event in trace:
            if event.kind is AgentEventKind.ACTION:
                actual_by_name[event.name].append(event)

        mismatches: list[ToolArgumentMismatch] = []
        evaluated_call_count = 0
        for call_number, expectation in enumerate(
            case.expected_tool_calls,
            start=1,
        ):
            has_rules = bool(
                expectation.required_arguments or expectation.numeric_ranges
            )
            if not actual_by_name[expectation.name]:
                if has_rules:
                    mismatches.append(
                        ToolArgumentMismatch(
                            expected_call_number=call_number,
                            tool_name=expectation.name,
                            reason="missing_call",
                        )
                    )
                continue

            event = actual_by_name[expectation.name].popleft()
            if not has_rules:
                continue
            evaluated_call_count += 1
            raw_arguments = event.data.get("arguments")
            if not isinstance(raw_arguments, dict):
                mismatches.append(
                    ToolArgumentMismatch(
                        expected_call_number=call_number,
                        tool_name=expectation.name,
                        reason="invalid_arguments",
                        actual=raw_arguments,
                    )
                )
                continue
            mismatches.extend(
                _evaluate_call(call_number, expectation, raw_arguments)
            )

        return ToolArgumentEvaluation(
            case_id=case.case_id,
            evaluated_call_count=evaluated_call_count,
            mismatches=mismatches,
            passed=not mismatches,
        )


def _evaluate_call(
    call_number: int,
    expectation: ExpectedToolCall,
    actual_arguments: dict[str, Any],
) -> list[ToolArgumentMismatch]:
    mismatches: list[ToolArgumentMismatch] = []
    for name, expected_value in expectation.required_arguments.items():
        if name not in actual_arguments:
            mismatches.append(
                _mismatch(
                    call_number,
                    expectation.name,
                    name,
                    "missing_argument",
                    expected=expected_value,
                )
            )
        elif actual_arguments[name] != expected_value:
            mismatches.append(
                _mismatch(
                    call_number,
                    expectation.name,
                    name,
                    "not_equal",
                    expected=expected_value,
                    actual=actual_arguments[name],
                )
            )

    for name, expected_range in expectation.numeric_ranges.items():
        if name not in actual_arguments:
            mismatches.append(
                _mismatch(
                    call_number,
                    expectation.name,
                    name,
                    "missing_argument",
                    expected=expected_range.model_dump(),
                )
            )
            continue
        value = actual_arguments[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            mismatches.append(
                _mismatch(
                    call_number,
                    expectation.name,
                    name,
                    "not_numeric",
                    expected=expected_range.model_dump(),
                    actual=value,
                )
            )
            continue
        if (
            expected_range.minimum is not None
            and value < expected_range.minimum
        ) or (
            expected_range.maximum is not None
            and value > expected_range.maximum
        ):
            mismatches.append(
                _mismatch(
                    call_number,
                    expectation.name,
                    name,
                    "out_of_range",
                    expected=expected_range.model_dump(),
                    actual=value,
                )
            )
    return mismatches


def _mismatch(
    call_number: int,
    tool_name: str,
    argument_name: str,
    reason: str,
    *,
    expected: Any = None,
    actual: Any = None,
) -> ToolArgumentMismatch:
    return ToolArgumentMismatch(
        expected_call_number=call_number,
        tool_name=tool_name,
        argument_name=argument_name,
        reason=reason,
        expected=expected,
        actual=actual,
    )


__all__ = ["ToolArgumentEvaluator"]
