from collections import Counter

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import (
    AgentEvaluationCase,
    ToolSelectionEvaluation,
)


class ToolSelectionEvaluator:
    """Compare expected and actual tool-call multiplicities, ignoring order."""

    def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
    ) -> ToolSelectionEvaluation:
        actual_tools = [
            event.name
            for event in trace
            if event.kind is AgentEventKind.ACTION
        ]
        missing_tools = _unmatched_items(case.expected_tools, actual_tools)
        unexpected_tools = _unmatched_items(actual_tools, case.expected_tools)
        forbidden_calls = [
            name for name in actual_tools if name in case.forbidden_tools
        ]
        return ToolSelectionEvaluation(
            case_id=case.case_id,
            expected_tools=list(case.expected_tools),
            actual_tools=actual_tools,
            missing_tools=missing_tools,
            unexpected_tools=unexpected_tools,
            forbidden_calls=forbidden_calls,
            passed=not missing_tools
            and not unexpected_tools
            and not forbidden_calls,
        )


def _unmatched_items(
    source: list[str],
    matched_against: list[str],
) -> list[str]:
    remaining = Counter(matched_against)
    unmatched: list[str] = []
    for item in source:
        if remaining[item] > 0:
            remaining[item] -= 1
        else:
            unmatched.append(item)
    return unmatched


__all__ = ["ToolSelectionEvaluator"]
