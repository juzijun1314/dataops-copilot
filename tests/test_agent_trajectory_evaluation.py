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


def observation(sequence: int, step: int, name: str, output: dict) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=step,
        kind=AgentEventKind.OBSERVATION,
        name=name,
        data={"output": output},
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
    assert [item.status for item in result.step_diagnoses] == [
        "passed",
        "passed",
    ]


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
    assert result.step_diagnoses[0].failure_type == "wrong_tool"
    assert result.step_diagnoses[0].expected_tool == "search_runbook"
    assert result.step_diagnoses[0].actual_tool == "get_task_status"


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
    assert result.step_diagnoses[1].failure_type == "wrong_tool"


def test_trajectory_diagnosis_attaches_observation_evidence() -> None:
    result = TrajectoryEvaluator().evaluate(
        case(),
        [
            action(1, "search_runbook", {"query": "Kafka"}),
            observation(
                2,
                1,
                "search_runbook",
                {"evidence": [{"chunk_id": "A", "content": "low throughput"}]},
            ),
            action(3, "get_task_status", {"task_id": "task-1"}),
            observation(4, 2, "get_task_status", {"status": "FAILED"}),
        ],
    )

    assert result.passed is True
    first = result.step_diagnoses[0]
    assert first.status == "passed"
    assert first.supporting_evidence[0].event_sequence == 2
    assert "low throughput" in first.supporting_evidence[0].output_preview
    second = result.step_diagnoses[1]
    assert second.supporting_evidence[0].tool_name == "get_task_status"
    assert "FAILED" in second.supporting_evidence[0].output_preview


def test_trajectory_diagnosis_explains_argument_mismatch() -> None:
    constrained = AgentEvaluationCase(
        case_id="arguments-001",
        question="Check the task",
        expected_tool_calls=[
            ExpectedToolCall(
                name="get_task_status",
                required_arguments={"task_id": "task-1"},
            )
        ],
    )

    result = TrajectoryEvaluator().evaluate(
        constrained,
        [action(1, "get_task_status", {"task_id": "wrong"})],
    )

    assert result.passed is False
    diagnosis = result.step_diagnoses[0]
    assert diagnosis.failure_type == "argument_mismatch"
    assert "expected 'task-1', got 'wrong'" in diagnosis.reason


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
