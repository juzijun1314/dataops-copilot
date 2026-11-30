import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, Field

from app.agents.loop import (
    AgentEventKind,
    AgentMaxStepsError,
    AgentRunFailedError,
    MinimalToolAgent,
)
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient


class GetTaskStatusArguments(BaseModel):
    task_id: str = Field(min_length=1)


def run_async(coro):
    return asyncio.run(coro)


def create_registry() -> ToolRegistry:
    async def get_task_status(arguments: BaseModel) -> dict[str, object]:
        assert isinstance(arguments, GetTaskStatusArguments)
        return {"task_id": arguments.task_id, "status": "FAILED"}

    return ToolRegistry(
        [
            RegisteredTool(
                name="get_task_status",
                description="Get task status",
                arguments_model=GetTaskStatusArguments,
                handler=get_task_status,
            )
        ]
    )


def test_agent_executes_tool_and_returns_final_answer() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content)
        if call_count == 1:
            assert len(body["messages"]) == 2
            return httpx.Response(
                200,
                json={
                    "decision": {
                        "tool_call": {
                            "name": "get_task_status",
                            "arguments": {"task_id": "task-123"},
                        }
                    },
                    "usage": {
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "total_tokens": 15,
                    },
                },
            )

        assert body["messages"][-1] == {
            "role": "tool",
            "content": json.dumps(
                {"task_id": "task-123", "status": "FAILED"},
                ensure_ascii=False,
            ),
            "tool_call_id": "call_2",
        }
        return httpx.Response(
            200,
            json={
                "decision": {"final_answer": "Task failed."},
                "usage": {
                    "input_tokens": 20,
                    "output_tokens": 5,
                    "total_tokens": 25,
                },
            },
        )

    agent = MinimalToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(handler),
        ),
        tool_registry=create_registry(),
    )

    result = run_async(agent.run("Why did task-123 fail?"))

    assert result.final_answer == "Task failed."
    assert result.total_tokens == 40
    assert len(result.steps) == 1
    assert result.steps[0].tool_result.output["status"] == "FAILED"
    assert [event.kind for event in result.trace] == [
        AgentEventKind.ACTION,
        AgentEventKind.OBSERVATION,
        AgentEventKind.FINAL_ANSWER,
    ]
    assert result.trace[0].data == {
        "arguments": {"task_id": "task-123"}
    }
    assert result.trace[1].data == {
        "output": {"task_id": "task-123", "status": "FAILED"}
    }
    assert call_count == 2


def test_agent_stops_at_maximum_steps() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "decision": {
                    "tool_call": {
                        "name": "get_task_status",
                        "arguments": {"task_id": "task-123"},
                    }
                }
            },
        )

    agent = MinimalToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(handler),
        ),
        tool_registry=create_registry(),
        max_steps=2,
    )

    with pytest.raises(AgentMaxStepsError, match="maximum steps: 2") as exc_info:
        run_async(agent.run("Why did task-123 fail?"))

    assert exc_info.value.trace[-1].kind == AgentEventKind.ERROR
    assert exc_info.value.trace[-1].name == "max_steps"


def test_agent_preserves_trace_when_tool_execution_fails() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "decision": {
                    "tool_call": {
                        "name": "get_task_status",
                        "arguments": {"task_id": "task-123"},
                    }
                }
            },
        )

    async def failing_tool(_arguments: BaseModel) -> dict[str, object]:
        raise TimeoutError("task service timed out")

    registry = ToolRegistry(
        [
            RegisteredTool(
                name="get_task_status",
                description="Get task status",
                arguments_model=GetTaskStatusArguments,
                handler=failing_tool,
            )
        ]
    )
    agent = MinimalToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(handler),
        ),
        tool_registry=registry,
    )

    with pytest.raises(AgentRunFailedError, match="step 1") as exc_info:
        run_async(agent.run("Why did task-123 fail?"))

    assert [event.kind for event in exc_info.value.trace] == [
        AgentEventKind.ACTION,
        AgentEventKind.ERROR,
    ]
    assert exc_info.value.trace[-1].data["error_type"] == "ToolTimeoutError"
    assert exc_info.value.__cause__ is not None
    assert isinstance(exc_info.value.__cause__.__cause__, TimeoutError)


def test_agent_preserves_trace_when_model_decision_is_invalid() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"decision": {}})

    agent = MinimalToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(handler),
        ),
        tool_registry=create_registry(),
    )

    with pytest.raises(AgentRunFailedError, match="step 1") as exc_info:
        run_async(agent.run("Why did task-123 fail?"))

    assert len(exc_info.value.trace) == 1
    assert exc_info.value.trace[0].kind == AgentEventKind.ERROR
    assert exc_info.value.trace[0].name == "model_decision"
    assert exc_info.value.trace[0].data["error_type"] == "LLMClientError"
