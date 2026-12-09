import asyncio

from app.agents.intent import AgentIntent
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.evaluation.case_evaluator import AgentCaseEvaluator, EvaluationStage
from app.evaluation.models import AgentEvaluationCase, ExpectedToolCall
from app.evaluation.quality import AgentQualityEvaluator, AgentQualityJudgment


class CountingJudge:
    def __init__(self, judgment: AgentQualityJudgment) -> None:
        self.judgment = judgment
        self.call_count = 0

    async def judge(self, **kwargs) -> AgentQualityJudgment:
        self.call_count += 1
        return self.judgment


def action(sequence: int, name: str) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.ACTION,
        name=name,
        data={"arguments": {}},
    )


def observation(sequence: int) -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=sequence,
        step=sequence,
        kind=AgentEventKind.OBSERVATION,
        name="search_runbook",
        data={
            "output": {
                "evidence": [
                    {"chunk_id": "A", "content": "Consumer throughput is low."}
                ]
            }
        },
    )


def golden_case() -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_tool_calls=[ExpectedToolCall(name="search_runbook")],
        expected_evidence_chunk_ids={"A"},
        expected_root_cause="Consumer throughput is too low.",
        reference_answer="Scale consumers because throughput is too low.",
        maximum_tool_calls=1,
    )


def passing_judgment() -> AgentQualityJudgment:
    return AgentQualityJudgment(
        root_cause_correctness_score=1.0,
        answer_correctness_score=1.0,
        groundedness_score=1.0,
        diagnosed_root_cause="Consumer throughput is too low.",
        rationale="All dimensions pass.",
    )


def test_case_passes_only_when_every_applicable_stage_passes() -> None:
    judge = CountingJudge(passing_judgment())
    evaluator = AgentCaseEvaluator(AgentQualityEvaluator(judge))

    result = asyncio.run(
        evaluator.evaluate(
            golden_case(),
            [action(1, "search_runbook"), observation(2)],
            "Scale consumers because throughput is too low.",
        )
    )

    assert result.passed is True
    assert result.failed_stages == []
    assert judge.call_count == 1


def test_case_still_runs_judge_after_deterministic_failures() -> None:
    judge = CountingJudge(passing_judgment())
    evaluator = AgentCaseEvaluator(AgentQualityEvaluator(judge))

    result = asyncio.run(
        evaluator.evaluate(
            golden_case(),
            [action(1, "wrong_tool")],
            "Consumer throughput is too low.",
        )
    )

    assert judge.call_count == 1
    assert result.quality.passed is True
    assert result.passed is False
    assert result.failed_stages == [
        EvaluationStage.TOOL_SELECTION,
        EvaluationStage.EVIDENCE,
        EvaluationStage.TRAJECTORY,
    ]
    assert result.failure_attribution is not None
    assert (
        result.failure_attribution.primary_stage
        is EvaluationStage.TOOL_SELECTION
    )
    assert result.failure_attribution.failures[0].primary is True
    assert "missing tools" in result.failure_attribution.failures[0].reason


def test_wrong_intent_fails_case_while_other_layers_still_pass() -> None:
    judge = CountingJudge(passing_judgment())
    evaluator = AgentCaseEvaluator(AgentQualityEvaluator(judge))
    case = golden_case().model_copy(
        update={"expected_intent": AgentIntent.DIAGNOSE_DELAY}
    )
    trace = [
        AgentTraceEvent(
            sequence=1,
            step=1,
            kind=AgentEventKind.INTENT,
            name="intent_classification",
            data={"intent": "query_status", "confidence": 0.9},
        ),
        action(2, "search_runbook"),
        observation(3),
    ]

    result = asyncio.run(
        evaluator.evaluate(
            case,
            trace,
            "Scale consumers because throughput is too low.",
        )
    )

    assert result.intent.passed is False
    assert result.tool_selection.passed is True
    assert result.trajectory.passed is True
    assert result.quality.passed is True
    assert result.failed_stages == [EvaluationStage.INTENT]
    assert result.passed is False
