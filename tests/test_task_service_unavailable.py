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


def test_model_service_unavailable_moves_task_to_retrying() -> None:
    def model_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            headers={"Retry-After": "4"},
            json={"error": "temporarily unavailable"},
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
        TaskCreate(name="unavailable-agent", payload={"query": "diagnose"})
    )

    with pytest.raises(TaskExecutionNeedsRetry) as exc_info:
        run_async(
            TaskCommandExecutor(service, handler).execute(submitted.task.id)
        )

    assert exc_info.value.retry_after_seconds == 4
    assert service.get(submitted.task.id).status is TaskStatus.RETRYING


def test_retry_safe_tool_service_unavailable_moves_task_to_retrying() -> None:
    class TemporaryDependencyError(Exception):
        retryable = True
        retry_after_seconds = 6.0

    def model_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "decision": {
                    "tool_call": {
                        "name": "search_runbook",
                        "arguments": {},
                    }
                }
            },
        )

    async def unavailable_tool(_arguments: BaseModel) -> dict[str, object]:
        raise TemporaryDependencyError("rerank temporarily unavailable")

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
                    name="search_runbook",
                    description="Search operational runbooks",
                    arguments_model=EmptyArguments,
                    handler=unavailable_tool,
                    retry_safe=True,
                )
            ]
        ),
    )
    handler = AgentTaskHandler(agent, service)
    submitted = TaskSubmissionService(service).submit(
        TaskCreate(name="rag-unavailable", payload={"query": "diagnose"})
    )

    with pytest.raises(TaskExecutionNeedsRetry) as exc_info:
        run_async(TaskCommandExecutor(service, handler).execute(submitted.task.id))

    assert exc_info.value.retry_after_seconds == 6.0
    assert service.get(submitted.task.id).status is TaskStatus.RETRYING
