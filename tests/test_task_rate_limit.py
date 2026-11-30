import asyncio

import httpx
import pytest
from pydantic import BaseModel

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient
from app.tasks.agent_handler import AgentTaskHandler
from app.tasks.execution import (
    TaskCommandExecutor,
    TaskExecutionNeedsRetry,
    TaskSubmissionService,
)
from app.tasks.models import TaskCreate, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class EmptyArguments(BaseModel):
    pass


def run_async(coro):
    return asyncio.run(coro)


def test_model_rate_limit_moves_task_to_retrying() -> None:
    def model_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "5"},
            json={"error": "rate limited"},
        )

    async def unused_tool(_arguments: BaseModel) -> dict[str, object]:
        return {}

    service = TaskService(InMemoryTaskRepository())
    agent = LangGraphToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(model_handler),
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
    )
    handler = AgentTaskHandler(agent, service)
    submitted = TaskSubmissionService(service).submit(
        TaskCreate(name="rate-limited-agent", payload={"query": "diagnose"})
    )

    with pytest.raises(TaskExecutionNeedsRetry) as exc_info:
        run_async(
            TaskCommandExecutor(service, handler).execute(submitted.task.id)
        )

    assert exc_info.value.retry_after_seconds == 5
    assert service.get(submitted.task.id).status is TaskStatus.RETRYING
