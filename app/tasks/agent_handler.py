from typing import Any

from app.agents.langgraph_agent import (
    LangGraphAgentPausedResult,
    LangGraphAgentRunResult,
    LangGraphToolAgent,
)
from app.agents.thread_lock import (
    NoopThreadExecutionLock,
    ThreadExecutionLock,
    ThreadLockUnavailableError,
)
from app.agents.loop import AgentRunFailedError
from app.observability.models import TraceContext
from app.tasks.execution import (
    HandlerSuccess,
    HandlerWaitingApproval,
    RetryableTaskError,
)
from app.tasks.models import Task
from app.tasks.service import TaskService


class AgentTaskHandler:
    """Adapt a LangGraph agent to the generic task Handler contract.

    The task payload is deliberately small and serializable.  A first run
    expects ``{"query": "..."}``; authenticated identity is read from the
    Task's server-owned ``actor_id``, never from payload. A resumed run uses
    ``approved`` and optional ``reason`` in the payload; its checkpoint/thread
    id is read from the persisted TaskResult rather than from process memory.
    """

    def __init__(
        self,
        agent: LangGraphToolAgent,
        task_service: TaskService,
        thread_lock: ThreadExecutionLock | None = None,
    ) -> None:
        self._agent = agent
        self._task_service = task_service
        self._thread_lock = thread_lock or NoopThreadExecutionLock()

    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> HandlerSuccess | HandlerWaitingApproval:
        query = task.payload.get("query")
        if not isinstance(query, str) or query == "":
            raise ValueError("task payload must contain a non-empty string query")

        try:
            previous_result = self._task_service.get_result(task.id)
            approved = task.payload.get("approved")
            thread_id = (
                previous_result.thread_id
                if previous_result is not None
                and previous_result.approval_request is not None
                else _optional_string(task.payload.get("thread_id"))
            )
            if thread_id is None:
                return await self._execute_agent(
                    task,
                    query,
                    previous_result,
                    approved,
                    trace_context,
                    thread_id,
                )
            async with self._thread_lock.hold(thread_id):
                return await self._execute_agent(
                    task,
                    query,
                    previous_result,
                    approved,
                    trace_context,
                    thread_id,
                )
        except ThreadLockUnavailableError as exc:
            raise RetryableTaskError(
                str(exc),
                retry_after_seconds=1,
                max_retries=60,
            ) from exc
        except AgentRunFailedError as exc:
            cause = exc.__cause__
            if cause is not None and bool(getattr(cause, "retryable", False)):
                raise RetryableTaskError(
                    str(cause),
                    retry_after_seconds=getattr(
                        cause,
                        "retry_after_seconds",
                        None,
                    ),
                    max_retries=getattr(cause, "max_retries", None),
                ) from exc
            raise

    async def _execute_agent(
        self,
        task: Task,
        query: str,
        previous_result,
        approved,
        trace_context: TraceContext,
        thread_id: str | None,
    ) -> HandlerSuccess | HandlerWaitingApproval:
        try:
            if (
                previous_result is not None
                and previous_result.approval_request is not None
            ):
                if not isinstance(approved, bool):
                    raise ValueError(
                        "resumed approval task payload must contain boolean approved"
                    )
                result = await self._agent.resume(
                    thread_id=thread_id,
                    approved=approved,
                    reason=_optional_string(task.payload.get("reason")),
                    trace_context=trace_context,
                )
            else:
                existing_state = (
                    await self._agent.get_state(thread_id)
                    if thread_id is not None
                    else None
                )
                if thread_id is not None and existing_state is not None:
                    result = await self._agent.continue_conversation(
                        thread_id=thread_id,
                        user_input=query,
                        user_id=task.actor_id,
                        trace_context=trace_context,
                    )
                else:
                    result = await self._agent.run(
                        user_input=query,
                        thread_id=thread_id,
                        user_id=task.actor_id,
                        trace_context=trace_context,
                    )
        except AgentRunFailedError:
            raise

        if isinstance(result, LangGraphAgentPausedResult):
            return HandlerWaitingApproval(result=result)
        if isinstance(result, LangGraphAgentRunResult):
            return HandlerSuccess(result=result)
        raise TypeError(f"unexpected Agent result: {type(result).__name__}")


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value == "":
        raise ValueError("optional task payload fields must be non-empty strings")
    return value


__all__ = ["AgentTaskHandler"]
