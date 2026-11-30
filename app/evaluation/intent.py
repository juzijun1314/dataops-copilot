from app.agents.intent import AgentIntent
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.models import AgentEvaluationCase, IntentEvaluation


class IntentEvaluator:
    def evaluate(
        self,
        case: AgentEvaluationCase,
        trace: list[AgentTraceEvent],
    ) -> IntentEvaluation:
        events = [event for event in trace if event.kind is AgentEventKind.INTENT]
        parsed: list[tuple[AgentIntent, float]] = []
        invalid_event_count = 0
        for event in events:
            raw_intent = event.data.get("intent")
            confidence = event.data.get("confidence")
            try:
                intent = AgentIntent(raw_intent)
            except (TypeError, ValueError):
                invalid_event_count += 1
                continue
            if (
                not isinstance(confidence, (int, float))
                or isinstance(confidence, bool)
                or not 0.0 <= float(confidence) <= 1.0
            ):
                invalid_event_count += 1
                continue
            parsed.append((intent, float(confidence)))

        actual_intent = parsed[0][0] if len(parsed) == 1 else None
        confidence = parsed[0][1] if len(parsed) == 1 else None
        if case.expected_intent is None:
            return IntentEvaluation(
                case_id=case.case_id,
                applicable=False,
                expected_intent=None,
                actual_intent=actual_intent,
                confidence=confidence,
                intent_event_count=len(events),
                invalid_event_count=invalid_event_count,
                passed=None,
            )
        passed = (
            len(events) == 1
            and len(parsed) == 1
            and invalid_event_count == 0
            and actual_intent is case.expected_intent
        )
        return IntentEvaluation(
            case_id=case.case_id,
            applicable=True,
            expected_intent=case.expected_intent,
            actual_intent=actual_intent,
            confidence=confidence,
            intent_event_count=len(events),
            invalid_event_count=invalid_event_count,
            passed=passed,
        )


__all__ = ["IntentEvaluator"]
