import asyncio

import httpx
from pydantic import BaseModel

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient
from app.observability.models import SpanStatus
from app.observability.tracing import InMemorySpanRepository, Tracer
from app.tasks.agent_handler import AgentTaskHandler
from app.tasks.execution import TaskCommandExecutor, TaskSubmissionService
from app.tasks.models import TaskCreate, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class EmptyArguments(BaseModel):
    pass


def run_async(coro):
    return asyncio.run(coro)


def test_task_and_agent_spans_form_one_parent_child_trace() -> None:
    model_call_count = 0

    def model_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal model_call_count
        model_call_count += 1
        if model_call_count == 1:
            return httpx.Response(
                200,
                json={
                    "decision": {
                        "tool_call": {
                            "name": "unused_tool",
                            "arguments": {},
                        }
                    }
                },
            )
        return httpx.Response(
            200,
            json={"decision": {"final_answer": "done"}},
        )

    async def unused_tool(_arguments: BaseModel) -> dict[str, object]:
        return {}

    span_repository = InMemorySpanRepository()
    tracer = Tracer(span_repository)
    service = TaskService(InMemoryTaskRepository())
    agent = LangGraphToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(model_handler),
            tracer=tracer,
        ),
        tool_registry=ToolRegistry(
            [
                RegisteredTool(
                    name="unused_tool",
                    description="Unused test tool",
                    arguments_model=EmptyArguments,
                    handler=unused_tool,
                )
            ]
        ),
        tracer=tracer,
    )
    submitted = TaskSubmissionService(service).submit(
        TaskCreate(name="traced-agent", payload={"query": "diagnose"})
    )

    result = run_async(
        TaskCommandExecutor(
            service,
            AgentTaskHandler(agent, service),
            tracer=tracer,
        ).execute(submitted.task.id)
    )

    assert result.status is TaskStatus.SUCCESS
    spans_by_name = {
        name: [span for span in span_repository.spans if span.name == name]
        for name in {span.name for span in span_repository.spans}
    }
    assert set(spans_by_name) == {
        "task.execute",
        "agent.run",
        "agent.model_step",
        "llm.request",
        "tool.execute",
    }
    task_span = spans_by_name["task.execute"][0]
    agent_span = spans_by_name["agent.run"][0]
    model_spans = spans_by_name["agent.model_step"]
    llm_spans = spans_by_name["llm.request"]
    tool_span = spans_by_name["tool.execute"][0]

    assert task_span.status is SpanStatus.SUCCESS
    assert agent_span.status is SpanStatus.SUCCESS
    assert agent_span.parent_span_id == task_span.span_id
    assert agent_span.trace_id == task_span.trace_id
    assert agent_span.attempt_id == task_span.attempt_id
    assert len(model_spans) == 2
    assert [span.attributes["agent.step"] for span in model_spans] == [1, 2]
    assert all(span.parent_span_id == agent_span.span_id for span in model_spans)
    assert len(llm_spans) == 2
    assert {span.parent_span_id for span in llm_spans} == {
        span.span_id for span in model_spans
    }
    assert all(span.attributes["llm.model"] == "test-model" for span in llm_spans)
    assert tool_span.parent_span_id == agent_span.span_id
    assert tool_span.attributes["tool.name"] == "unused_tool"
    assert tool_span.attributes["tool.outcome"] == "success"
