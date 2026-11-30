from collections import Counter
from typing import Any

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import AgentEvaluationCase, EvidenceEvaluation


class EvidenceEvaluator:
    """Evaluate unique evidence Chunk IDs found in tool observations."""

    def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
    ) -> EvidenceEvaluation:
        expected = set(case.expected_evidence_chunk_ids)
        if not expected:
            return EvidenceEvaluation(
                case_id=case.case_id,
                applicable=False,
                expected_chunk_ids=[],
                actual_chunk_ids=[],
                matched_chunk_ids=[],
                missing_chunk_ids=[],
                unexpected_chunk_ids=[],
                duplicate_chunk_ids=[],
                invalid_item_count=0,
            )

        actual_items, invalid_item_count = _extract_evidence_ids(trace)
        counts = Counter(actual_items)
        actual = set(actual_items)
        matched = expected & actual
        missing = expected - actual
        unexpected = actual - expected
        duplicates = {chunk_id for chunk_id, count in counts.items() if count > 1}
        precision = len(matched) / len(actual) if actual else 0.0
        recall = len(matched) / len(expected)
        passed = (
            not missing
            and not unexpected
            and not duplicates
            and invalid_item_count == 0
        )
        return EvidenceEvaluation(
            case_id=case.case_id,
            applicable=True,
            expected_chunk_ids=sorted(expected),
            actual_chunk_ids=sorted(actual),
            matched_chunk_ids=sorted(matched),
            missing_chunk_ids=sorted(missing),
            unexpected_chunk_ids=sorted(unexpected),
            duplicate_chunk_ids=sorted(duplicates),
            invalid_item_count=invalid_item_count,
            precision=precision,
            recall=recall,
            passed=passed,
        )


def _extract_evidence_ids(
    trace: list[AgentTraceEvent],
) -> tuple[list[str], int]:
    chunk_ids: list[str] = []
    invalid_item_count = 0
    for event in trace:
        if event.kind is not AgentEventKind.OBSERVATION:
            continue
        output = event.data.get("output")
        if not isinstance(output, dict):
            continue
        evidence = output.get("evidence")
        if evidence is None:
            continue
        if not isinstance(evidence, list):
            invalid_item_count += 1
            continue
        for item in evidence:
            chunk_id = _chunk_id(item)
            if chunk_id is None:
                invalid_item_count += 1
            else:
                chunk_ids.append(chunk_id)
    return chunk_ids, invalid_item_count


def _chunk_id(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    chunk_id = item.get("chunk_id")
    if not isinstance(chunk_id, str) or chunk_id == "":
        return None
    return chunk_id


__all__ = ["EvidenceEvaluator"]
