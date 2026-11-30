import asyncio
import json
from uuid import uuid4

import httpx
from pydantic import BaseModel

from app.agents.intent import (
    AgentIntent,
    IntentDecision,
    StructuredIntentClassifier,
)
from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.loop import AgentEventKind
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient, LLMUsage, StructuredLLMResponse
from app.observability.models import TraceContext
from app.observability.tracing import InMemorySpanRepository, Tracer


class EmptyArguments(BaseModel):
    pass


class RecordingStructuredClient:
    def __init__(self) -> None:
        self.messages = []

    async def complete_structured(
        self,
        messages,
        response_model,
        max_output_tokens=128,
        trace_context=None,
    ):
        self.messages = messages
        assert response_model is IntentDecision
        assert max_output_tokens == 128
        return StructuredLLMResponse(
            output=IntentDecision(
                intent=AgentIntent.DIAGNOSE_DELAY,
                confidence=0.91,
            ),
            usage=LLMUsage(input_tokens=8, output_tokens=2, total_tokens=10),
        )


def test_structured_intent_classifier_uses_closed_taxonomy_prompt() -> None:
    client = RecordingStructuredClient()

    result = asyncio.run(
        StructuredIntentClassifier(client).classify("Why is the task delayed?")
    )

    assert result.decision.intent is AgentIntent.DIAGNOSE_DELAY
    assert result.usage is not None
    assert result.usage.total_tokens == 10
    assert "diagnose_delay" in client.messages[0].content
    assert client.messages[1].content == "Why is the task delayed?"


def test_langgraph_intent_node_records_trace_span_and_token_usage() -> None:
    def model_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "response_format" in body:
            return httpx.Response(
                200,
                json={
                    "content": json.dumps(
                        {
                            "intent": "diagnose_failure",
                            "confidence": 0.96,
                        }
                    ),
                    "usage": {
                        "input_tokens": 8,
                        "output_tokens": 2,
                        "total_tokens": 10,
                    },
                },
            )
        assert body["messages"][1]["content"] == "Why did the task fail?"
        return httpx.Response(
            200,
            json={
                "decision": {"final_answer": "The executor failed."},
                "usage": {
                    "input_tokens": 5,
                    "output_tokens": 2,
                    "total_tokens": 7,
                },
            },
        )

    async def unused_tool(_arguments: BaseModel):
        return {}

    spans = InMemorySpanRepository()
    tracer = Tracer(spans)
    llm_client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(model_handler),
        tracer=tracer,
    )
    agent = LangGraphToolAgent(
        llm_client=llm_client,
        tool_registry=ToolRegistry(
            [
                RegisteredTool(
                    name="get_task_status",
                    description="Get task status",
                    arguments_model=EmptyArguments,
                    handler=unused_tool,
                )
            ]
        ),
        intent_classifier=StructuredIntentClassifier(llm_client),
        tracer=tracer,
    )

    result = asyncio.run(
        agent.run(
            "Why did the task fail?",
            thread_id="intent-thread",
            trace_context=TraceContext(
                trace_id="intent-trace",
                attempt_id=uuid4(),
            ),
        )
    )

    assert [event.kind for event in result.trace] == [
        AgentEventKind.INTENT,
        AgentEventKind.FINAL_ANSWER,
    ]
    assert result.trace[0].data == {
        "intent": "diagnose_failure",
        "confidence": 0.96,
    }
    assert result.total_tokens == 17
    assert result.usage == LLMUsage(
        input_tokens=13,
        output_tokens=4,
        total_tokens=17,
    )
    intent_span = next(
        span for span in spans.spans if span.name == "agent.intent_classification"
    )
    assert intent_span.attributes["agent.intent"] == "diagnose_failure"
    assert intent_span.attributes["agent.intent_confidence"] == 0.96
    intent_llm_span = next(
        span
        for span in spans.spans
        if span.name == "llm.request"
        and span.attributes["llm.operation"] == "complete_structured"
    )
    assert intent_llm_span.parent_span_id == intent_span.span_id
    assert intent_llm_span.attributes["llm.response_model"] == "IntentDecision"
    assert intent_llm_span.attributes["llm.input_tokens"] == 8
    assert intent_llm_span.attributes["llm.output_tokens"] == 2
    assert intent_llm_span.attributes["llm.total_tokens"] == 10
    state = asyncio.run(agent.get_state("intent-thread"))
    assert state is not None
    assert state["intent"].intent is AgentIntent.DIAGNOSE_FAILURE
