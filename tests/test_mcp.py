import asyncio
from typing import Any

import pytest

from app.agents.mcp import (
    MCPCallToolResult,
    MCPTool,
    MCPToolAdapter,
)
from app.agents.tools import ToolExecutionError, ToolNotAllowedError
from app.clients.llm_client import LLMToolCall


class FakeMCPClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[MCPTool]:
        return [
            MCPTool(
                name="get_task_status",
                description="Get the current status of a task",
                input_schema={
                    "type": "object",
                    "properties": {"task_id": {"type": "string"}},
                    "required": ["task_id"],
                },
            )
        ]

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> MCPCallToolResult:
        self.calls.append((name, arguments))
        return MCPCallToolResult(
            content=[
                {
                    "type": "text",
                    "text": f"Task {arguments['task_id']} is FAILED",
                }
            ]
        )


def run_async(coro):
    return asyncio.run(coro)


def test_adapter_discovers_mcp_tools_for_the_model() -> None:
    adapter = MCPToolAdapter(FakeMCPClient())

    definitions = run_async(adapter.refresh_definitions())

    assert len(definitions) == 1
    assert definitions[0].name == "get_task_status"
    assert definitions[0].input_schema["required"] == ["task_id"]


def test_adapter_requires_refresh_before_reading_cached_definitions() -> None:
    adapter = MCPToolAdapter(FakeMCPClient())

    with pytest.raises(RuntimeError, match="have not been refreshed"):
        adapter.definitions()


def test_adapter_filters_cached_definitions_for_the_current_agent() -> None:
    adapter = MCPToolAdapter(FakeMCPClient())
    run_async(adapter.refresh_definitions())

    assert adapter.definitions(allowed_tool_names=set()) == []


def test_adapter_forwards_an_allowed_tool_call_to_mcp() -> None:
    client = FakeMCPClient()
    adapter = MCPToolAdapter(client)
    run_async(adapter.refresh_definitions())

    result = run_async(
        adapter.execute(
            LLMToolCall(
                name="get_task_status",
                arguments={"task_id": "task-123"},
            ),
            allowed_tool_names={"get_task_status"},
        )
    )

    assert client.calls == [("get_task_status", {"task_id": "task-123"})]
    assert result.output["content"][0]["text"] == "Task task-123 is FAILED"


def test_adapter_rejects_unauthorized_tool_before_remote_call() -> None:
    client = FakeMCPClient()
    adapter = MCPToolAdapter(client)
    run_async(adapter.refresh_definitions())

    with pytest.raises(ToolNotAllowedError, match="not allowed"):
        run_async(
            adapter.execute(
                LLMToolCall(
                    name="get_task_status",
                    arguments={"task_id": "task-123"},
                ),
                allowed_tool_names=set(),
            )
        )

    assert client.calls == []


def test_adapter_translates_mcp_error_result() -> None:
    class FailingMCPClient(FakeMCPClient):
        async def call_tool(
            self,
            name: str,
            arguments: dict[str, Any],
        ) -> MCPCallToolResult:
            return MCPCallToolResult(
                content=[{"type": "text", "text": "task service timed out"}],
                is_error=True,
            )

    adapter = MCPToolAdapter(FailingMCPClient())
    run_async(adapter.refresh_definitions())

    with pytest.raises(ToolExecutionError, match="get_task_status"):
        run_async(
            adapter.execute(
                LLMToolCall(
                    name="get_task_status",
                    arguments={"task_id": "task-123"},
                )
            )
        )
