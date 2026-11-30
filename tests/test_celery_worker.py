from contextlib import nullcontext
import asyncio

from celery import Celery

from app.tasks.execution import TaskCommandExecutor, TaskSubmissionService
from app.observability.models import TraceContext
from app.tasks.models import Task, TaskCreate, TaskStatus
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService
from app.tasks.worker import register_execute_task


class RecordingHandler:
    def __init__(self) -> None:
        self.tasks: list[Task] = []

    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> None:
        self.tasks.append(task)


def test_registered_celery_task_executes_command_in_eager_mode() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    handler = RecordingHandler()
    executor = TaskCommandExecutor(task_service, handler)
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="celery-worker-test")
    )
    celery_app = Celery("worker-test", broker="memory://", backend="cache+memory://")
    celery_app.conf.task_always_eager = True
    execute_task = register_execute_task(
        celery_app,
        lambda: nullcontext(executor),
    )

    first = execute_task.apply(args=[str(submitted.task.id)]).get()
    second = execute_task.apply(args=[str(submitted.task.id)]).get()

    assert first["status"] == TaskStatus.SUCCESS
    assert second["status"] == TaskStatus.SUCCESS
    assert len(handler.tasks) == 1
    assert execute_task.acks_late is True


def test_registered_task_uses_injected_async_runner() -> None:
    task_service = TaskService(InMemoryTaskRepository())
    executor = TaskCommandExecutor(task_service, RecordingHandler())
    submitted = TaskSubmissionService(task_service).submit(
        TaskCreate(name="runner-test")
    )
    celery_app = Celery("runner-test", broker="memory://", backend="cache+memory://")
    celery_app.conf.task_always_eager = True
    calls = 0

    def recording_runner(coroutine):
        nonlocal calls
        calls += 1
        return asyncio.run(coroutine)

    execute_task = register_execute_task(
        celery_app,
        lambda: nullcontext(executor),
        async_runner=recording_runner,
    )

    result = execute_task.apply(args=[str(submitted.task.id)]).get()

    assert result["status"] == TaskStatus.SUCCESS
    assert calls == 1
