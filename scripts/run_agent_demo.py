#!/usr/bin/env python3
import asyncio
import json
import sys

import httpx
from pydantic import BaseModel, Field

from app.agents.loop import MinimalToolAgent
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient


class GetTaskStatusArguments(BaseModel):
    task_id: str = Field(min_length=1)


async def get_task_status(arguments: BaseModel) -> dict[str, object]:
    assert isinstance(arguments, GetTaskStatusArguments)
    return {
        "task_id": arguments.task_id,
        "status": "FAILED",
        "error_code": "UPSTREAM_DELAY",
    }


def create_mock_model_transport() -> httpx.MockTransport:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content)

        if call_count == 1:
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
                        "input_tokens": 30,
                        "output_tokens": 10,
                        "total_tokens": 40,
                    },
                },
            )

        tool_messages = [
            message for message in body["messages"] if message["role"] == "tool"
        ]
        if not tool_messages:
            raise AssertionError("The second model request must contain a tool result")
        tool_result = json.loads(tool_messages[-1]["content"])
        return httpx.Response(
            200,
            json={
                "decision": {
                    "final_answer": (
                        f"任务 {tool_result['task_id']} 当前为 FAILED，"
                        "错误码为 UPSTREAM_DELAY，初步判断是上游延迟。"
                    )
                },
                "usage": {
                    "input_tokens": 55,
                    "output_tokens": 24,
                    "total_tokens": 79,
                },
            },
        )

    return httpx.MockTransport(handler)


async def main() -> None:
    user_input = " ".join(sys.argv[1:]).strip()
    if not user_input:
        user_input = input("请输入问题：").strip()

    registry = ToolRegistry(
        [
            RegisteredTool(
                name="get_task_status",
                description="Get the current status and error code of a task",
                arguments_model=GetTaskStatusArguments,
                handler=get_task_status,
            )
        ]
    )
    llm_client = LLMClient(
        base_url="https://mock-llm.local",
        model="mock-agent-model",
        transport=create_mock_model_transport(),
    )
    agent = MinimalToolAgent(
        llm_client=llm_client,
        tool_registry=registry,
        max_steps=3,
    )

    result = await agent.run(user_input)

    print(f"用户输入：{user_input}")
    for step in result.steps:
        print(f"步骤 {step.number}：模型选择工具 {step.tool_call.name}")
        print(f"  参数：{step.tool_call.arguments}")
        print(f"  工具结果：{step.tool_result.output}")
    print(f"最终回答：{result.final_answer}")
    print(f"模型 Token 合计：{result.total_tokens}")
    print("结构化 ReAct Trace：")
    for event in result.trace:
        print(
            f"  {event.sequence}. step={event.step} "
            f"kind={event.kind} name={event.name} data={event.data}"
        )


if __name__ == "__main__":
    asyncio.run(main())
