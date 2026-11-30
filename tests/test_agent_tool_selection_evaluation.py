import pytest

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import AgentEvaluationCase, ExpectedToolCall
from app.evaluation.tool_selection import ToolSelectionEvaluator


def action(sequence: int, name: str) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.ACTION,
        name=name,
        data={"arguments": {}},
    )


def test_tool_selection_passes_for_matching_call_counts() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[
            ExpectedToolCall(name="search_runbook"),
            ExpectedToolCall(name="get_task_status"),
        ],
    )

    result = ToolSelectionEvaluator().evaluate(
        case,
        [action(1, "get_task_status"), action(2, "search_runbook")],
    )

    assert result.passed is True
    assert result.missing_tools == []
    assert result.unexpected_tools == []


def test_duplicate_call_is_one_unexpected_tool_occurrence() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[ExpectedToolCall(name="search_runbook")],
    )

    result = ToolSelectionEvaluator().evaluate(
        case,
        [action(1, "search_runbook"), action(2, "search_runbook")],
    )

    assert result.passed is False
    assert result.missing_tools == []
    assert result.unexpected_tools == ["search_runbook"]


def test_evaluator_reports_missing_unexpected_and_forbidden_calls() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[ExpectedToolCall(name="search_runbook")],
        forbidden_tools={"delete_task"},
    )

    result = ToolSelectionEvaluator().evaluate(
        case,
        [action(1, "delete_task")],
    )

    assert result.passed is False
    assert result.missing_tools == ["search_runbook"]
    assert result.unexpected_tools == ["delete_task"]
    assert result.forbidden_calls == ["delete_task"]


def test_case_rejects_a_tool_that_is_expected_and_forbidden() -> None:
    with pytest.raises(ValueError, match="both expected and forbidden"):
        AgentEvaluationCase(
            case_id="invalid",
            question="question",
            expected_tool_calls=[ExpectedToolCall(name="delete_task")],
            forbidden_tools={"delete_task"},
        )
