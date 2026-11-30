from app.agents.intent import AgentIntent
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.intent import IntentEvaluator
from app.evaluation.models import AgentEvaluationCase


def intent_event(sequence: int, intent: object, confidence: object = 0.9):
    return AgentTraceEvent(
        sequence=sequence,
        step=1,
        kind=AgentEventKind.INTENT,
        name="intent_classification",
        data={"intent": intent, "confidence": confidence},
    )


def test_expected_intent_matches_single_valid_trace_event() -> None:
    case = AgentEvaluationCase(
        case_id="delay-1",
        question="Why is the task delayed?",
        expected_intent=AgentIntent.DIAGNOSE_DELAY,
    )

    result = IntentEvaluator().evaluate(
        case,
        [intent_event(1, "diagnose_delay", 0.93)],
    )

    assert result.applicable is True
    assert result.actual_intent is AgentIntent.DIAGNOSE_DELAY
    assert result.confidence == 0.93
    assert result.passed is True


def test_missing_wrong_duplicate_or_invalid_intent_fails() -> None:
    case = AgentEvaluationCase(
        case_id="delay-1",
        question="Why is the task delayed?",
        expected_intent=AgentIntent.DIAGNOSE_DELAY,
    )
    evaluator = IntentEvaluator()

    missing = evaluator.evaluate(case, [])
    wrong = evaluator.evaluate(case, [intent_event(1, "query_status")])
    duplicate = evaluator.evaluate(
        case,
        [
            intent_event(1, "diagnose_delay"),
            intent_event(2, "diagnose_delay"),
        ],
    )
    invalid = evaluator.evaluate(
        case,
        [intent_event(1, "not-an-intent", "high")],
    )

    assert missing.passed is False
    assert wrong.passed is False
    assert wrong.actual_intent is AgentIntent.QUERY_STATUS
    assert duplicate.passed is False
    assert duplicate.intent_event_count == 2
    assert duplicate.actual_intent is None
    assert invalid.passed is False
    assert invalid.invalid_event_count == 1


def test_unconfigured_intent_is_not_applicable_to_case_gate() -> None:
    case = AgentEvaluationCase(case_id="legacy", question="question")

    result = IntentEvaluator().evaluate(
        case,
        [intent_event(1, "diagnose_failure")],
    )

    assert result.applicable is False
    assert result.actual_intent is AgentIntent.DIAGNOSE_FAILURE
    assert result.passed is None
