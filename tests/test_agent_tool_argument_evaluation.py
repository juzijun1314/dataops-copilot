from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import (
    AgentEvaluationCase,
    ExpectedToolCall,
    NumericRange,
)
from app.evaluation.tool_arguments import ToolArgumentEvaluator


def action(sequence: int, name: str, arguments: object) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.ACTION,
        name=name,
        data={"arguments": arguments},
    )


def test_argument_evaluator_accepts_extra_arguments_and_valid_ranges() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[
            ExpectedToolCall(
                name="search_runbook",
                required_arguments={"tenant_id": "tenant-1"},
                numeric_ranges={"top_k": NumericRange(minimum=1, maximum=10)},
            )
        ],
    )

    result = ToolArgumentEvaluator().evaluate(
        case,
        [
            action(
                1,
                "search_runbook",
                {
                    "tenant_id": "tenant-1",
                    "top_k": 5,
                    "query": "Kafka consumer backlog",
                },
            )
        ],
    )

    assert result.passed is True
    assert result.evaluated_call_count == 1
    assert result.mismatches == []


def test_argument_evaluator_reports_exact_and_range_failures() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[
            ExpectedToolCall(
                name="search_runbook",
                required_arguments={"tenant_id": "tenant-1"},
                numeric_ranges={"top_k": NumericRange(minimum=1, maximum=10)},
            )
        ],
    )

    result = ToolArgumentEvaluator().evaluate(
        case,
        [
            action(
                1,
                "search_runbook",
                {"tenant_id": "tenant-2", "top_k": 20},
            )
        ],
    )

    assert result.passed is False
    assert [item.reason for item in result.mismatches] == [
        "not_equal",
        "out_of_range",
    ]


def test_argument_evaluator_reports_a_missing_expected_call() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[
            ExpectedToolCall(
                name="search_runbook",
                required_arguments={"tenant_id": "tenant-1"},
            )
        ],
    )

    result = ToolArgumentEvaluator().evaluate(case, [])

    assert result.passed is False
    assert result.mismatches[0].reason == "missing_call"
