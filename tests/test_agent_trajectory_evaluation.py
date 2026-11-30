import pytest

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import AgentEvaluationCase, ExpectedToolCall
from app.evaluation.trajectory import TrajectoryEvaluator


def action(sequence: int, name: str, arguments: dict) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.ACTION,
        name=name,
        data={"arguments": arguments},
    )


def case() -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[
            ExpectedToolCall(name="search_runbook"),
            ExpectedToolCall(name="get_task_status"),
        ],
        maximum_tool_calls=2,
    )


def test_trajectory_passes_for_the_exact_tool_sequence() -> None:
    result = TrajectoryEvaluator().evaluate(
        case(),
        [
            action(1, "search_runbook", {"query": "Kafka"}),
            action(2, "get_task_status", {"task_id": "task-1"}),
        ],
    )

    assert result.passed is True
    assert result.order_matches is True
    assert result.first_divergence_call_number is None


def test_trajectory_fails_when_tools_are_called_in_reverse_order() -> None:
    result = TrajectoryEvaluator().evaluate(
        case(),
        [
            action(1, "get_task_status", {"task_id": "task-1"}),
            action(2, "search_runbook", {"query": "Kafka"}),
        ],
    )

    assert result.passed is False
    assert result.order_matches is False
    assert result.first_divergence_call_number == 1


def test_trajectory_reports_an_extra_repeated_call() -> None:
    result = TrajectoryEvaluator().evaluate(
        case(),
        [
            action(1, "search_runbook", {"query": "Kafka"}),
            action(2, "search_runbook", {"query": "Kafka"}),
            action(3, "get_task_status", {"task_id": "task-1"}),
        ],
    )

    assert result.passed is False
    assert result.first_divergence_call_number == 2
    assert result.exceeds_maximum_tool_calls is True
    assert result.repeated_calls[0].first_call_number == 1
    assert result.repeated_calls[0].repeated_call_number == 2


def test_same_tool_with_different_arguments_is_not_a_repeated_call() -> None:
    multi_hop_case = AgentEvaluationCase(
        case_id="upstream-001",
        question="Follow the dependency and find the root cause",
        expected_tool_calls=[
            ExpectedToolCall(name="query_task_logs"),
            ExpectedToolCall(name="query_task_logs"),
        ],
        maximum_tool_calls=2,
    )

    result = TrajectoryEvaluator().evaluate(
        multi_hop_case,
        [
            action(
                1,
                "query_task_logs",
                {"task_id": "daily-order-summary"},
            ),
            action(
                2,
                "query_task_logs",
                {"task_id": "order-detail-sync"},
            ),
        ],
    )

    assert result.passed is True
    assert result.repeated_calls == []


def test_case_rejects_an_expected_trajectory_above_its_own_limit() -> None:
    with pytest.raises(ValueError, match="must not exceed"):
        AgentEvaluationCase(
            case_id="invalid",
            question="question",
            expected_tool_calls=[
                ExpectedToolCall(name="one"),
                ExpectedToolCall(name="two"),
            ],
            maximum_tool_calls=1,
        )
