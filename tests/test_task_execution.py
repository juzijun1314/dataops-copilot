import asyncio
import json
import logging
from io import StringIO

from app.tasks.execution import (
    HandlerSuccess,
    InMemoryTaskQueue,
    RetryableTaskError,
    TaskCommandExecutor,
    TaskExecutionNeedsRetry,
    TaskSubmissionService,
    TaskWorker,
)
from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.observability.models import SpanStatus, TraceContext
from app.observability.logging import JsonFormatter, get_log_context
from app.observability.tracing import InMemorySpanRepository, Tracer
from app.tasks.models import Task, TaskAttemptStatus, TaskCreate, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class RecordingHandler:
    def __init__(self, error: Exception | None = None) -> None:
        self.tasks: list[Task] = []
        self.trace_contexts: list[TraceContext] = []
        self._error = error

    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> None:
        self.tasks.append(task)
        self.trace_contexts.append(trace_context)
        if self._error is not None:
            raise self._error


def run_async(coro):
    return asyncio.run(coro)


def build_execution_components(
    handler: RecordingHandler,
) -> tuple[TaskService, InMemoryTaskQueue, TaskSubmissionService, TaskWorker]:
    task_service = TaskService(InMemoryTaskRepository())
    queue = InMemoryTaskQueue()
    submission_service = TaskSubmissionService(task_service)
    worker = TaskWorker(queue, TaskCommandExecutor(task_service, handler))
    return task_service, queue, submission_service, worker


def test_submit_and_worker_complete_task_successfully() -> None:
    handler = RecordingHandler()
    span_repository = InMemorySpanRepository()
    task_service = TaskService(InMemoryTaskRepository())
    queue = InMemoryTaskQueue()
    submission_service = TaskSubmissionService(task_service)
    worker = TaskWorker(
        queue,
        TaskCommandExecutor(
            task_service,
            handler,
            tracer=Tracer(span_repository),
        ),
    )

    submitted = submission_service.submit(
        TaskCreate(name="rag-evaluation", payload={"dataset": "support-v1"})
    )

    assert submitted.created is True
    assert submitted.task.status is TaskStatus.QUEUED
    assert submitted.task.version == 2
    assert queue.size() == 0

    # The Outbox publisher would perform this delivery in production.
    run_async(queue.enqueue(submitted.task.id))

    work_result = run_async(worker.run_once())

    assert work_result.status is TaskStatus.SUCCESS
    assert work_result.error is None
    assert task_service.get(submitted.task.id).version == 4
    assert [task.status for task in handler.tasks] == [TaskStatus.RUNNING]
    attempts = task_service._repository.list_attempts(submitted.task.id)
    assert handler.trace_contexts[0].trace_id == submitted.task.trace_id
    assert handler.trace_contexts[0].attempt_id == attempts[0].id
    assert len(span_repository.spans) == 1
    task_span = span_repository.spans[0]
    assert task_span.name == "task.execute"
    assert task_span.status is SpanStatus.SUCCESS
    assert task_span.trace_id == submitted.task.trace_id
    assert task_span.attempt_id == attempts[0].id
    assert task_span.parent_span_id is None
    assert task_span.attributes["task.status"] == "SUCCESS"
    assert handler.trace_contexts[0].parent_span_id == task_span.span_id
    assert [attempt.status for attempt in attempts] == [TaskAttemptStatus.SUCCESS]
    assert [event.to_status for event in task_service.list_events(submitted.task.id)] == [
        TaskStatus.CREATED,
        TaskStatus.QUEUED,
        TaskStatus.RUNNING,
        TaskStatus.SUCCESS,
    ]


def test_executor_binds_and_restores_worker_log_context() -> None:
    class ContextRecordingHandler:
        def __init__(self) -> None:
            self.context: dict[str, object] = {}

        async def execute(
            self,
            task: Task,
            trace_context: TraceContext,
        ) -> None:
            self.context = get_log_context()

    handler = ContextRecordingHandler()
    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="logged-task")
    )

    result = run_async(
        TaskCommandExecutor(task_service, handler).execute(submitted.task.id)
    )

    [attempt] = task_service._repository.list_attempts(submitted.task.id)
    assert result.status is TaskStatus.SUCCESS
    assert handler.context == {
        "trace_id": submitted.task.trace_id,
        "task_id": str(submitted.task.id),
        "attempt_id": str(attempt.id),
    }
    assert get_log_context() == {}


def test_agent_success_saves_result_and_finishes_once() -> None:
    class AgentHandler:
        async def execute(
            self,
            task: Task,
            trace_context: TraceContext,
        ) -> HandlerSuccess:
            return HandlerSuccess(
                result=LangGraphAgentRunResult(
                    final_answer="done",
                    steps=[],
                    trace=[],
                    total_tokens=7,
                    thread_id="thread-1",
                )
            )

    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="agent-result")
    )
    result = run_async(
        TaskCommandExecutor(task_service, AgentHandler()).execute(submitted.task.id)
    )

    assert result.status is TaskStatus.SUCCESS
    assert task_service.get_result(submitted.task.id).final_answer == "done"
    assert task_service.get(submitted.task.id).version == 4
    assert len(task_service._repository.list_attempts(submitted.task.id)) == 1


def test_worker_marks_task_failed_when_handler_raises() -> None:
    handler = RecordingHandler(RuntimeError("model provider timed out"))
    span_repository = InMemorySpanRepository()
    task_service = TaskService(InMemoryTaskRepository())
    queue = InMemoryTaskQueue()
    submission_service = TaskSubmissionService(task_service)
    worker = TaskWorker(
        queue,
        TaskCommandExecutor(
            task_service,
            handler,
            tracer=Tracer(span_repository),
        ),
    )
    submitted = submission_service.submit(TaskCreate(name="agent-run"))
    run_async(queue.enqueue(submitted.task.id))

    work_result = run_async(worker.run_once())

    assert work_result.status is TaskStatus.FAILED
    assert work_result.error == "model provider timed out"
    assert task_service.get(submitted.task.id).status is TaskStatus.FAILED
    assert task_service._repository.list_attempts(submitted.task.id)[0].status is (
        TaskAttemptStatus.FAILED
    )
    assert span_repository.spans[0].name == "task.execute"
    assert span_repository.spans[0].status is SpanStatus.ERROR
    assert span_repository.spans[0].attributes["task.status"] == "FAILED"


def test_final_task_failure_is_logged_as_error() -> None:
    output = StringIO()
    log_handler = logging.StreamHandler(output)
    log_handler.setFormatter(JsonFormatter())
    execution_logger = logging.getLogger("app.tasks.execution")
    execution_logger.addHandler(log_handler)
    previous_level = execution_logger.level
    previous_disabled = execution_logger.disabled
    execution_logger.setLevel(logging.INFO)
    execution_logger.disabled = False
    try:
        handler = RecordingHandler(RuntimeError("model failed"))
        task_service = TaskService(InMemoryTaskRepository())
        submitted = TaskSubmissionService(task_service).submit(
            TaskCreate(name="failed-logged-task")
        )

        run_async(
            TaskCommandExecutor(task_service, handler).execute(submitted.task.id)
        )
    finally:
        execution_logger.removeHandler(log_handler)
        execution_logger.setLevel(previous_level)
        execution_logger.disabled = previous_disabled

    events = [json.loads(line) for line in output.getvalue().splitlines()]
    completed = next(
        event
        for event in events
        if event["event"] == "task.execution_completed"
    )
    assert completed["level"] == "ERROR"
    assert completed["task.status"] == "FAILED"


def test_same_idempotency_key_is_not_enqueued_twice() -> None:
    handler = RecordingHandler()
    _, queue, submission_service, _ = build_execution_components(handler)
    command = TaskCreate(name="evaluation", idempotency_key="eval-support-v1")

    first = submission_service.submit(command)
    second = submission_service.submit(command)

    assert first.created is True
    assert second.created is False
    assert second.task.id == first.task.id
    assert second.task.status is TaskStatus.QUEUED
    assert queue.size() == 0


def test_worker_skips_task_cancelled_after_it_was_enqueued() -> None:
    handler = RecordingHandler()
    task_service, queue, submission_service, worker = build_execution_components(handler)
    submitted = submission_service.submit(TaskCreate(name="cancelled-evaluation"))
    run_async(queue.enqueue(submitted.task.id))
    task_service.cancel(submitted.task.id)

    work_result = run_async(worker.run_once())

    assert work_result.status is TaskStatus.CANCELLED
    assert handler.tasks == []


def test_running_task_cooperatively_cancels_handler_and_attempt() -> None:
    class BlockingHandler:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.cancelled = asyncio.Event()

        async def execute(
            self,
            task: Task,
            trace_context: TraceContext,
        ) -> None:
            self.started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled.set()
                raise

    async def scenario() -> None:
        handler = BlockingHandler()
        task_service = TaskService(InMemoryTaskRepository())
        submitted = TaskSubmissionService(task_service).submit(
            TaskCreate(name="running-cancellation")
        )
        executor = TaskCommandExecutor(
            task_service,
            handler,
            cancellation_poll_interval_seconds=0.001,
        )

        execution = asyncio.create_task(executor.execute(submitted.task.id))
        await handler.started.wait()

        requested = task_service.cancel(submitted.task.id)
        assert requested.status is TaskStatus.CANCEL_REQUESTED

        result = await asyncio.wait_for(execution, timeout=1)

        assert result.status is TaskStatus.CANCELLED
        assert handler.cancelled.is_set()
        [attempt] = task_service._repository.list_attempts(submitted.task.id)
        assert attempt.status is TaskAttemptStatus.CANCELLED
        assert attempt.last_error == "cancelled by user"
        assert [
            event.to_status
            for event in task_service.list_events(submitted.task.id)
        ] == [
            TaskStatus.CREATED,
            TaskStatus.QUEUED,
            TaskStatus.RUNNING,
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.CANCELLED,
        ]

    run_async(scenario())


def test_duplicate_execute_command_does_not_run_handler_twice() -> None:
    handler = RecordingHandler()
    task_service, _, submission_service, _ = build_execution_components(handler)
    submitted = submission_service.submit(TaskCreate(name="deduplicated-task"))
    executor = TaskCommandExecutor(task_service, handler)

    first = run_async(executor.execute(submitted.task.id))
    second = run_async(executor.execute(submitted.task.id))

    assert first.status is TaskStatus.SUCCESS
    assert second.status is TaskStatus.SUCCESS
    assert len(handler.tasks) == 1


def test_retryable_error_moves_task_to_retrying_then_can_succeed() -> None:
    class FailOnceHandler:
        def __init__(self) -> None:
            self.call_count = 0

        async def execute(
            self,
            task: Task,
            trace_context: TraceContext,
        ) -> None:
            self.call_count += 1
            if self.call_count == 1:
                raise RetryableTaskError(
                    "provider temporarily unavailable",
                    retry_after_seconds=2,
                    max_retries=12,
                )

    handler = FailOnceHandler()
    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="retryable-task")
    )
    executor = TaskCommandExecutor(task_service, handler)

    try:
        run_async(executor.execute(submitted.task.id))
    except TaskExecutionNeedsRetry as exc:
        assert str(exc) == "provider temporarily unavailable"
        assert exc.retry_after_seconds == 2
        assert exc.max_retries == 12
    else:
        raise AssertionError("expected retry signal")

    assert task_service.get(submitted.task.id).status is TaskStatus.RETRYING
    assert task_service._repository.list_attempts(submitted.task.id)[0].status is (
        TaskAttemptStatus.FAILED
    )

    result = run_async(executor.execute(submitted.task.id))

    assert result.status is TaskStatus.SUCCESS
    assert handler.call_count == 2
    assert [attempt.attempt_number for attempt in task_service._repository.list_attempts(submitted.task.id)] == [1, 2]
    assert [attempt.status for attempt in task_service._repository.list_attempts(submitted.task.id)] == [
        TaskAttemptStatus.FAILED,
        TaskAttemptStatus.SUCCESS,
    ]


def test_retry_exhaustion_moves_retrying_task_to_failed() -> None:
    handler = RecordingHandler(RetryableTaskError("still unavailable"))
    task_service = TaskService(InMemoryTaskRepository())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="exhausted-task")
    )
    executor = TaskCommandExecutor(task_service, handler)

    try:
        run_async(executor.execute(submitted.task.id))
    except TaskExecutionNeedsRetry:
        pass

    result = executor.fail_retry_exhausted(
        submitted.task.id,
        "retry limit reached",
    )

    assert result.status is TaskStatus.FAILED
    assert result.error == "retry limit reached"
