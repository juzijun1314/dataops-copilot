import asyncio
import json
import sys
from pathlib import Path

import httpx

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.mcp import MCPToolAdapter
from app.clients.llm_client import LLMClient
from app.clients.mcp_client import StdioMCPClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_async(coro):
    return asyncio.run(coro)


def test_langgraph_agent_calls_a_real_stdio_mcp_tool() -> None:
    async def scenario() -> None:
        model_call_count = 0

        def model_handler(request: httpx.Request) -> httpx.Response:
            nonlocal model_call_count
            model_call_count += 1
            body = json.loads(request.content)

            assert [tool["function"]["name"] for tool in body["tools"]] == [
                "get_task_status"
            ]
            if model_call_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "decision": {
                            "tool_call": {
                                "name": "get_task_status",
                                "arguments": {"task_id": "order_daily"},
                            }
                        }
                    },
                )

            tool_messages = [
                message
                for message in body["messages"]
                if message["role"] == "tool"
            ]
            assert len(tool_messages) == 1
            assert "order_daily" in tool_messages[0]["content"]
            assert "FAILED" in tool_messages[0]["content"]
            return httpx.Response(
                200,
                json={
                    "decision": {
                        "final_answer": "order_daily is currently FAILED."
                    }
                },
            )

        async with StdioMCPClient(
            command=sys.executable,
            args=["-m", "app.mcp_servers.task_server"],
            cwd=PROJECT_ROOT,
        ) as mcp_client:
            tool_provider = MCPToolAdapter(mcp_client)
            await tool_provider.refresh_definitions()
            agent = LangGraphToolAgent(
                llm_client=LLMClient(
                    base_url="https://llm.example.test",
                    model="test-model",
                    transport=httpx.MockTransport(model_handler),
                ),
                tool_provider=tool_provider,
                allowed_tool_names={"get_task_status"},
            )

            result = await agent.run(
                "What is the status of order_daily?",
                thread_id="mcp-run-123",
            )

        assert result.final_answer == "order_daily is currently FAILED."
        assert result.steps[0].tool_call.name == "get_task_status"
        assert "FAILED" in result.steps[0].tool_result.output["content"][0][
            "text"
        ]
        assert model_call_count == 2

    run_async(scenario())
