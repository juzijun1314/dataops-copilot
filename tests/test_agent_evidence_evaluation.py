import pytest

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.evidence import EvidenceEvaluator
from app.evaluation.models import AgentEvaluationCase


def observation(sequence: int, evidence: object) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.OBSERVATION,
        name="search_runbook",
        data={"output": {"evidence": evidence}},
    )


def test_evidence_precision_and_recall_are_computed_from_chunk_ids() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_evidence_chunk_ids={"A", "B"},
    )

    result = EvidenceEvaluator().evaluate(
        case,
        [observation(1, [{"chunk_id": "A"}, {"chunk_id": "X"}])],
    )

    assert result.applicable is True
    assert result.precision == pytest.approx(0.5)
    assert result.recall == pytest.approx(0.5)
    assert result.matched_chunk_ids == ["A"]
    assert result.missing_chunk_ids == ["B"]
    assert result.unexpected_chunk_ids == ["X"]
    assert result.passed is False


def test_evidence_evaluator_reports_duplicates_and_invalid_items() -> None:
    case = AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_evidence_chunk_ids={"A"},
    )

    result = EvidenceEvaluator().evaluate(
        case,
        [
            observation(
                1,
                [{"chunk_id": "A"}, {"chunk_id": "A"}, {"source": "x"}],
            )
        ],
    )

    assert result.precision == pytest.approx(1.0)
    assert result.recall == pytest.approx(1.0)
    assert result.duplicate_chunk_ids == ["A"]
    assert result.invalid_item_count == 1
    assert result.passed is False


def test_evidence_evaluation_is_not_applicable_without_expectations() -> None:
    case = AgentEvaluationCase(
        case_id="small-talk",
        question="Hello",
    )

    result = EvidenceEvaluator().evaluate(case, [])

    assert result.applicable is False
    assert result.precision is None
    assert result.recall is None
    assert result.passed is None
