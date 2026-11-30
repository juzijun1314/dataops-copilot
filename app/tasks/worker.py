import asyncio
from collections.abc import Callable, Coroutine
from contextlib import AbstractContextManager
from typing import Any, Protocol, TypeVar
from uuid import UUID

from celery import Celery, Task

from app.tasks.execution import TaskCommandExecutor, TaskExecutionNeedsRetry


ExecutorFactory = Callable[[], AbstractContextManager[TaskCommandExecutor]]
Result = TypeVar("Result")


class AsyncRunner(Protocol):
    def __call__(self, coroutine: Coroutine[Any, Any, Result]) -> Result: ...


def register_execute_task(
    celery_app: Celery,
    executor_factory: ExecutorFactory,
    async_runner: AsyncRunner = asyncio.run,
) -> Task:
    @celery_app.task(
        bind=True,
        name="app.tasks.worker.execute_task",
        acks_late=True,
        max_retries=3,
    )
    def execute_task(self: Task, task_id: str) -> dict[str, object]:
        parsed_task_id = UUID(task_id)
        with executor_factory() as executor:
            try:
                result = async_runner(executor.execute(parsed_task_id))
            except TaskExecutionNeedsRetry as exc:
                max_retries = (
                    exc.max_retries
                    if exc.max_retries is not None
                    else self.max_retries
                )
                if self.request.retries >= max_retries:
                    result = executor.fail_retry_exhausted(
                        parsed_task_id,
                        str(exc),
                    )
                else:
                    countdown = (
                        exc.retry_after_seconds
                        if exc.retry_after_seconds is not None
                        else min(2 ** self.request.retries, 60)
                    )
                    raise self.retry(
                        exc=exc,
                        countdown=countdown,
                        max_retries=max_retries,
                    )
        return result.model_dump(mode="json")

    return execute_task


__all__ = ["AsyncRunner", "register_execute_task"]
