import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.thread_lock import ThreadLockUnavailableError
from app.tasks.agent_handler import AgentTaskHandler
from app.tasks.execution import RetryableTaskError
from app.tasks.models import TaskCreate
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService
from app.observability.models import TraceContext


class IdentityRecordingAgent:
    def __init__(self, *, has_state: bool = False) -> None:
        self.user_id = None
        self.has_state = has_state
        self.continued_thread_id = None
        self.continued_trace_context = None

    async def get_state(self, thread_id):
        return {"messages": []} if self.has_state else None

    async def run(self, *, user_id=None, thread_id=None, **kwargs):
        self.user_id = user_id
        return LangGraphAgentRunResult(
            thread_id=thread_id or "identity-thread",
            final_answer="done",
            steps=[],
            trace=[],
            total_tokens=0,
        )

    async def continue_conversation(
        self, thread_id, user_input, *, user_id=None, trace_context=None
    ):
        self.user_id = user_id
        self.continued_thread_id = thread_id
        self.continued_trace_context = trace_context
        return LangGraphAgentRunResult(
            thread_id=thread_id,
            final_answer="continued",
            steps=[],
            trace=[],
            total_tokens=0,
        )


class BusyThreadLock:
    @asynccontextmanager
    async def hold(self, thread_id: str) -> AsyncIterator[None]:
        raise ThreadLockUnavailableError(thread_id)
        yield


def test_agent_handler_uses_task_actor_not_payload_user_id() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    task = task_service.create(
        TaskCreate(
            name="agent-run",
            payload={"query": "diagnose", "user_id": "forged-admin"},
        ),
        actor_id="authenticated-user",
    ).task
    agent = IdentityRecordingAgent()

    asyncio.run(
        AgentTaskHandler(agent, task_service).execute(
            task,
            TraceContext(trace_id="identity-trace", attempt_id=uuid4()),
        )
    )

    assert agent.user_id == "authenticated-user"


def test_agent_handler_continues_existing_thread_with_current_trace() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    task = task_service.create(
        TaskCreate(
            name="agent-run",
            payload={"query": "next turn", "thread_id": "session-123"},
        ),
        actor_id="authenticated-user",
    ).task
    agent = IdentityRecordingAgent(has_state=True)
    trace_context = TraceContext(trace_id="continuation-trace", attempt_id=uuid4())

    asyncio.run(
        AgentTaskHandler(agent, task_service).execute(task, trace_context)
    )

    assert agent.continued_thread_id == "session-123"
    assert agent.user_id == "authenticated-user"
    assert agent.continued_trace_context == trace_context


def test_agent_handler_retries_instead_of_waiting_for_busy_thread() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    task = task_service.create(
        TaskCreate(
            name="agent-run",
            payload={"query": "next turn", "thread_id": "session-123"},
        ),
        actor_id="authenticated-user",
    ).task

    with pytest.raises(RetryableTaskError) as raised:
        asyncio.run(
            AgentTaskHandler(
                IdentityRecordingAgent(has_state=True),
                task_service,
                thread_lock=BusyThreadLock(),
            ).execute(
                task,
                TraceContext(trace_id="busy-trace", attempt_id=uuid4()),
            )
        )

    assert raised.value.retry_after_seconds == 1
    assert raised.value.max_retries == 60
