import asyncio
import json
from uuid import uuid4

import httpx

from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.clients.llm_client import LLMClient, StructuredLLMResponse
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import (
    AgentQualityEvaluator,
    AgentQualityJudgment,
    StructuredAgentQualityJudge,
)
from app.observability.models import TraceContext
from app.observability.tracing import InMemorySpanRepository, Tracer


def observation() -> AgentTraceEvent:
    return AgentTraceEvent(
        sequence=1,
        step=1,
        kind=AgentEventKind.OBSERVATION,
        name="search_runbook",
        data={
            "output": {
                "evidence": [
                    {
                        "chunk_id": "kafka-lag",
                        "content": "Consumer throughput is below producer throughput.",
                    }
                ]
            }
        },
    )


def quality_case() -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id="kafka-001",
        question="Why is Kafka backlogged?",
        expected_root_cause="Consumer throughput is too low.",
        reference_answer="Scale consumers because throughput is too low.",
    )


class FixedJudge:
    def __init__(self, judgment: AgentQualityJudgment) -> None:
        self.judgment = judgment
        self.calls = []

    async def judge(self, **kwargs) -> AgentQualityJudgment:
        self.calls.append(kwargs)
        return self.judgment


class CapturingStructuredClient:
    def __init__(self, judgment: AgentQualityJudgment) -> None:
        self.judgment = judgment
        self.messages = []
        self.response_model = None

    async def complete_structured(
        self,
        messages,
        response_model,
        max_output_tokens: int = 512,
    ):
        self.messages = messages
        self.response_model = response_model
        return StructuredLLMResponse(output=self.judgment)


def test_quality_dimensions_are_gated_independently_then_combined() -> None:
    judge = FixedJudge(
        AgentQualityJudgment(
            root_cause_correctness_score=1.0,
            answer_correctness_score=0.7,
            groundedness_score=0.9,
            diagnosed_root_cause="Consumer throughput is too low.",
            missing_or_incorrect_facts=["The scaling recommendation is incomplete."],
            rationale="The cause is correct but the full answer is incomplete.",
        )
    )

    result = asyncio.run(
        AgentQualityEvaluator(judge).evaluate(
            quality_case(),
            [observation()],
            "Consumer throughput is too low.",
        )
    )

    assert result.root_cause_passed is True
    assert result.answer_correctness_passed is False
    assert result.groundedness_passed is True
    assert result.passed is False
    assert judge.calls[0]["evidence_by_chunk_id"] == {
        "kafka-lag": "Consumer throughput is below producer throughput."
    }


def test_structured_judge_requests_three_independent_scores() -> None:
    judgment = AgentQualityJudgment(
        root_cause_correctness_score=1.0,
        answer_correctness_score=1.0,
        groundedness_score=1.0,
        diagnosed_root_cause="Consumer throughput is too low.",
        rationale="All three dimensions pass independently.",
    )
    client = CapturingStructuredClient(judgment)
    judge = StructuredAgentQualityJudge(client)

    actual = asyncio.run(
        judge.judge(
            question="Why is Kafka backlogged?",
            candidate_answer="Consumer throughput is too low.",
            evidence_by_chunk_id={"c1": "Consumer throughput is low."},
            expected_root_cause="Consumer throughput is too low.",
            reference_answer="Scale consumers because throughput is too low.",
        )
    )

    assert actual.judgment == judgment
    assert actual.usage is None
    assert client.response_model is AgentQualityJudgment
    assert "three dimensions independently" in client.messages[0].content
    assert '<chunk id="c1">' in client.messages[1].content


def test_case_evaluation_is_parent_of_judge_llm_span() -> None:
    def judge_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": json.dumps(
                    {
                        "root_cause_correctness_score": 1.0,
                        "answer_correctness_score": 1.0,
                        "groundedness_score": 1.0,
                        "diagnosed_root_cause": (
                            "Consumer throughput is too low."
                        ),
                        "rationale": "All dimensions pass.",
                    }
                ),
                "usage": {
                    "input_tokens": 40,
                    "output_tokens": 12,
                    "total_tokens": 52,
                },
            },
        )

    spans = InMemorySpanRepository()
    tracer = Tracer(spans)
    judge_client = LLMClient(
        base_url="https://judge.example.test",
        model="judge-model",
        transport=httpx.MockTransport(judge_handler),
        tracer=tracer,
    )
    evaluator = AgentCaseEvaluator(
        AgentQualityEvaluator(StructuredAgentQualityJudge(judge_client)),
        tracer=tracer,
    )

    result = asyncio.run(
        evaluator.evaluate(
            quality_case(),
            [observation()],
            "Scale consumers because throughput is too low.",
            trace_context=TraceContext(
                trace_id="evaluation-trace",
                attempt_id=uuid4(),
                parent_span_id="task-execute-span",
            ),
        )
    )

    assert result.passed is True
    assert result.quality.judge_usage is not None
    assert result.quality.judge_usage.input_tokens == 40
    assert result.quality.judge_usage.output_tokens == 12
    assert result.quality.judge_usage.total_tokens == 52
    case_span = next(
        span for span in spans.spans if span.name == "evaluation.case"
    )
    judge_span = next(
        span for span in spans.spans if span.name == "llm.request"
    )
    assert case_span.parent_span_id == "task-execute-span"
    assert case_span.attributes["evaluation.case_id"] == "kafka-001"
    assert case_span.attributes["evaluation.passed"] is True
    assert case_span.attributes["evaluation.failed_stages"] == []
    assert judge_span.parent_span_id == case_span.span_id
    assert judge_span.attributes["llm.model"] == "judge-model"
    assert (
        judge_span.attributes["llm.response_model"]
        == "AgentQualityJudgment"
    )
    assert judge_span.attributes["llm.input_tokens"] == 40
    assert judge_span.attributes["llm.output_tokens"] == 12
    assert judge_span.attributes["llm.total_tokens"] == 52
