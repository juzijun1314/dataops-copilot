import asyncio
import sys
from pathlib import Path

import pytest

from app.agents.mcp import MCPToolAdapter
from app.clients.llm_client import LLMToolCall
from app.clients.mcp_client import StdioMCPClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_async(coro):
    return asyncio.run(coro)


def test_stdio_client_requires_an_open_session() -> None:
    client = StdioMCPClient(
        command=sys.executable,
        args=["-m", "app.mcp_servers.task_server"],
        cwd=PROJECT_ROOT,
    )

    with pytest.raises(RuntimeError, match="async context manager"):
        run_async(client.list_tools())


def test_real_stdio_mcp_server_discovers_and_executes_tool() -> None:
    async def scenario() -> None:
        async with StdioMCPClient(
            command=sys.executable,
            args=["-m", "app.mcp_servers.task_server"],
            cwd=PROJECT_ROOT,
        ) as client:
            adapter = MCPToolAdapter(client)

            definitions = await adapter.refresh_definitions()
            result = await adapter.execute(
                LLMToolCall(
                    name="get_task_status",
                    arguments={"task_id": "order_daily"},
                ),
                allowed_tool_names={"get_task_status"},
            )

            assert [definition.name for definition in definitions] == [
                "get_task_status"
            ]
            assert definitions[0].input_schema["required"] == ["task_id"]
            assert result.output["content"][0]["type"] == "text"
            assert "order_daily" in result.output["content"][0]["text"]
            assert "FAILED" in result.output["content"][0]["text"]

    run_async(scenario())
