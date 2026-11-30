import asyncio
import logging
from datetime import UTC, datetime
from typing import Protocol, TypeAlias
from uuid import uuid4
from uuid import UUID

from pydantic import BaseModel

from app.observability.models import SpanStatus, TraceContext
from app.observability.logging import bind_log_context
from app.observability.tracing import Tracer
from app.tasks.models import (
    Task,
    TaskAttempt,
    TaskAttemptStatus,
    TaskCreate,
    TaskStatus,
    TaskTransition,
    TaskResult,
)
from app.tasks.service import (
    TaskCreateResult,
    TaskService,
    TaskVersionConflictError,
)


logger = logging.getLogger(__name__)


class TaskQueue(Protocol):
    async def enqueue(self, task_id: UUID) -> None: ...

    async def dequeue(self) -> UUID: ...


class TaskHandler(Protocol):
    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> "HandlerOutcome | None": ...


class HandlerSuccess(BaseModel):
    """A completed business operation with an Agent result."""

    result: object


class HandlerWaitingApproval(BaseModel):
    """The business operation paused at a human-approval checkpoint."""

    result: object


HandlerOutcome: TypeAlias = HandlerSuccess | HandlerWaitingApproval


class TaskWorkResult(BaseModel):
    task_id: UUID
    status: TaskStatus
    error: str | None = None


class RetryableTaskError(Exception):
    """A temporary business dependency failure that may succeed later."""

    def __init__(
        self,
        message: str,
        retry_after_seconds: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.retry_after_seconds = retry_after_seconds
        self.max_retries = max_retries
        super().__init__(message)


class TaskExecutionNeedsRetry(Exception):
    def __init__(
        self,
        task_id: UUID,
        message: str,
        retry_after_seconds: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.task_id = task_id
        self.retry_after_seconds = retry_after_seconds
        self.max_retries = max_retries
        super().__init__(message)


class TaskCancellationRequested(Exception):
    """The durable task state requested cooperative execution cancellation."""


class InMemoryTaskQueue:
    """Process-local queue for tests and learning, not durable production work."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[UUID] = asyncio.Queue()

    async def enqueue(self, task_id: UUID) -> None:
        await self._queue.put(task_id)

    async def dequeue(self) -> UUID:
        return await self._queue.get()

    def size(self) -> int:
        return self._queue.qsize()


class TaskSubmissionService:
    def __init__(self, task_service: TaskService) -> None:
        self._task_service = task_service

    def submit(
        self,
        command: TaskCreate,
        *,
        actor_id: str | None = None,
    ) -> TaskCreateResult:
        result = self._task_service.create(command, actor_id=actor_id)
        if not result.created:
            return result

        task = result.task
        queued_task = self._task_service.transition(
            task.id,
            TaskTransition(
                target_status=TaskStatus.QUEUED,
                expected_version=task.version,
            ),
        )
        return TaskCreateResult(task=queued_task, created=True)


class TaskCommandExecutor:
    def __init__(
        self,
        task_service: TaskService,
        handler: TaskHandler,
        tracer: Tracer | None = None,
        cancellation_poll_interval_seconds: float = 0.25,
    ) -> None:
        if cancellation_poll_interval_seconds <= 0:
            raise ValueError("cancellation poll interval must be positive")
        self._task_service = task_service
        self._handler = handler
        self._tracer = tracer
        self._cancellation_poll_interval_seconds = (
            cancellation_poll_interval_seconds
        )

    async def execute(self, task_id: UUID) -> TaskWorkResult:
        queued_task = self._task_service.get(task_id)

        if queued_task.status not in {TaskStatus.QUEUED, TaskStatus.RETRYING}:
            return TaskWorkResult(
                task_id=task_id,
                status=queued_task.status,
            )

        claim = self._task_service.claim_for_execution(
            task_id=task_id,
            expected_version=queued_task.version,
            lease_token=uuid4(),
        )
        if claim is None:
            latest_task = self._task_service.get(task_id)
            return TaskWorkResult(task_id=task_id, status=latest_task.status)

        running_task = claim.task
        attempt = claim.attempt
        trace_context = TraceContext(
            trace_id=running_task.trace_id,
            attempt_id=attempt.id,
        )
        with bind_log_context(
            trace_id=running_task.trace_id,
            task_id=str(task_id),
            attempt_id=str(attempt.id),
        ):
            logger.info(
                "Task execution started",
                extra={
                    "event": "task.execution_started",
                    "task.attempt_number": attempt.attempt_number,
                },
            )
            try:
                result = await self._execute_with_tracing(
                    task_id,
                    running_task,
                    attempt,
                    trace_context,
                )
            except TaskExecutionNeedsRetry:
                logger.warning(
                    "Task execution scheduled for retry",
                    extra={"event": "task.execution_retrying"},
                )
                raise
            completion_log = (
                logger.error
                if result.status in {TaskStatus.FAILED, TaskStatus.TIMEOUT}
                else logger.info
            )
            completion_log(
                "Task execution completed",
                extra={
                    "event": "task.execution_completed",
                    "task.status": result.status.value,
                },
            )
            return result

    async def _execute_with_tracing(
        self,
        task_id: UUID,
        running_task: Task,
        attempt: TaskAttempt,
        trace_context: TraceContext,
    ) -> TaskWorkResult:
        if self._tracer is None:
            return await self._execute_claimed(
                task_id,
                running_task,
                attempt,
                trace_context,
            )

        async with self._tracer.span(
            "task.execute",
            trace_context,
            {
                "task.id": str(task_id),
                "task.name": running_task.name,
                "task.attempt_number": attempt.attempt_number,
            },
        ) as scope:
            try:
                result = await self._execute_claimed(
                    task_id,
                    running_task,
                    attempt,
                    scope.context,
                )
            except TaskExecutionNeedsRetry:
                scope.set_attribute("task.status", TaskStatus.RETRYING.value)
                raise
            scope.set_attribute("task.status", result.status.value)
            if result.status in {TaskStatus.FAILED, TaskStatus.TIMEOUT}:
                scope.set_status(SpanStatus.ERROR)
            elif result.status is TaskStatus.CANCELLED:
                scope.set_status(SpanStatus.CANCELLED)
            return result

    async def _execute_claimed(
        self,
        task_id: UUID,
        running_task: Task,
        attempt: TaskAttempt,
        trace_context: TraceContext,
    ) -> TaskWorkResult:
        try:
            handler_result = await self._execute_handler_until_cancelled(
                task_id,
                running_task,
                trace_context,
            )
            if self._task_service.get(task_id).status is TaskStatus.CANCEL_REQUESTED:
                raise TaskCancellationRequested
            if isinstance(handler_result, HandlerWaitingApproval):
                result = handler_result.result
                now = datetime.now(UTC).replace(tzinfo=None)
                paused_task = self._task_service.finish_execution_with_result(
                    task_id=task_id,
                    expected_task_version=running_task.version,
                    attempt_id=attempt.id,
                    lease_token=attempt.lease_token,
                    attempt_status=TaskAttemptStatus.PAUSED,
                    target_task_status=TaskStatus.WAITING_APPROVAL,
                    result=TaskResult(
                        task_id=task_id,
                        thread_id=result.thread_id,
                        final_answer=None,
                        steps=[],
                        trace=[],
                        total_tokens=0,
                        approval_request=result.approval_request.model_dump(
                            mode="json"
                        ),
                        created_at=now,
                        updated_at=now,
                    ),
                )
                return TaskWorkResult(
                    task_id=task_id,
                    status=paused_task.status,
                )
            if isinstance(handler_result, HandlerSuccess):
                result = handler_result.result
                now = datetime.now(UTC).replace(tzinfo=None)
                succeeded_task = self._task_service.finish_execution_with_result(
                    task_id=task_id,
                    expected_task_version=running_task.version,
                    attempt_id=attempt.id,
                    lease_token=attempt.lease_token,
                    attempt_status=TaskAttemptStatus.SUCCESS,
                    target_task_status=TaskStatus.SUCCESS,
                    result=TaskResult(
                        task_id=task_id,
                        thread_id=result.thread_id,
                        final_answer=result.final_answer,
                        steps=[step.model_dump(mode="json") for step in result.steps],
                        trace=[event.model_dump(mode="json") for event in result.trace],
                        total_tokens=result.total_tokens,
                        created_at=now,
                        updated_at=now,
                    ),
                )
                return TaskWorkResult(
                    task_id=task_id,
                    status=succeeded_task.status,
                )
        except TaskCancellationRequested:
            return self._confirm_cancellation(task_id, attempt)
        except RetryableTaskError as exc:
            if self._task_service.get(task_id).status is TaskStatus.CANCEL_REQUESTED:
                return self._confirm_cancellation(task_id, attempt)
            self._task_service.finish_execution(
                task_id=task_id,
                expected_task_version=running_task.version,
                attempt_id=attempt.id,
                lease_token=attempt.lease_token,
                attempt_status=TaskAttemptStatus.FAILED,
                target_task_status=TaskStatus.RETRYING,
                last_error=str(exc),
            )
            raise TaskExecutionNeedsRetry(
                task_id,
                str(exc),
                retry_after_seconds=exc.retry_after_seconds,
                max_retries=exc.max_retries,
            ) from exc
        except TaskVersionConflictError:
            if self._task_service.get(task_id).status is TaskStatus.CANCEL_REQUESTED:
                return self._confirm_cancellation(task_id, attempt)
            raise
        except Exception as exc:
            if self._task_service.get(task_id).status is TaskStatus.CANCEL_REQUESTED:
                return self._confirm_cancellation(task_id, attempt)
            failed_task = self._task_service.finish_execution(
                task_id=task_id,
                expected_task_version=running_task.version,
                attempt_id=attempt.id,
                lease_token=attempt.lease_token,
                attempt_status=TaskAttemptStatus.FAILED,
                target_task_status=TaskStatus.FAILED,
                last_error=str(exc),
            )
            return TaskWorkResult(
                task_id=task_id,
                status=failed_task.status,
                error=str(exc),
            )

        succeeded_task = self._task_service.finish_execution(
            task_id=task_id,
            expected_task_version=running_task.version,
            attempt_id=attempt.id,
            lease_token=attempt.lease_token,
            attempt_status=TaskAttemptStatus.SUCCESS,
            target_task_status=TaskStatus.SUCCESS,
        )
        return TaskWorkResult(
            task_id=task_id,
            status=succeeded_task.status,
        )

    async def _execute_handler_until_cancelled(
        self,
        task_id: UUID,
        running_task: Task,
        trace_context: TraceContext,
    ) -> HandlerOutcome | None:
        handler_task = asyncio.create_task(
            self._handler.execute(running_task, trace_context)
        )
        try:
            while True:
                done, _ = await asyncio.wait(
                    {handler_task},
                    timeout=self._cancellation_poll_interval_seconds,
                )
                if done:
                    return handler_task.result()
                if (
                    self._task_service.get(task_id).status
                    is TaskStatus.CANCEL_REQUESTED
                ):
                    handler_task.cancel()
                    try:
                        await handler_task
                    except asyncio.CancelledError:
                        pass
                    raise TaskCancellationRequested
        except asyncio.CancelledError:
            handler_task.cancel()
            try:
                await handler_task
            except asyncio.CancelledError:
                pass
            raise

    def _confirm_cancellation(
        self,
        task_id: UUID,
        attempt: TaskAttempt,
    ) -> TaskWorkResult:
        cancelled = self._task_service.confirm_cancellation(
            task_id,
            attempt.id,
            attempt.lease_token,
        )
        return TaskWorkResult(task_id=task_id, status=cancelled.status)

    def fail_retry_exhausted(
        self,
        task_id: UUID,
        error: str,
    ) -> TaskWorkResult:
        retrying_task = self._task_service.get(task_id)
        if retrying_task.status != TaskStatus.RETRYING:
            return TaskWorkResult(
                task_id=task_id,
                status=retrying_task.status,
                error=error,
            )
        failed_task = self._task_service.transition(
            task_id,
            TaskTransition(
                target_status=TaskStatus.FAILED,
                expected_version=retrying_task.version,
            ),
        )
        return TaskWorkResult(
            task_id=task_id,
            status=failed_task.status,
            error=error,
        )


class TaskWorker:
    def __init__(
        self,
        queue: TaskQueue,
        executor: TaskCommandExecutor,
    ) -> None:
        self._queue = queue
        self._executor = executor

    async def run_once(self) -> TaskWorkResult:
        task_id = await self._queue.dequeue()
        return await self._executor.execute(task_id)
