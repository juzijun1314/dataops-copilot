from app.observability.models import TraceContext
from app.tasks.execution import HandlerOutcome, TaskHandler
from app.tasks.models import Task


class TaskHandlerNotRegisteredError(Exception):
    def __init__(self, task_name: str) -> None:
        self.task_name = task_name
        super().__init__(f"No task handler registered for: {task_name}")


class TaskHandlerRegistry:
    """Route Task types while keeping the generic executor business-agnostic."""

    def __init__(self, default_handler: TaskHandler | None = None) -> None:
        self._default_handler = default_handler
        self._handlers: dict[str, TaskHandler] = {}

    def register(self, task_name: str, handler: TaskHandler) -> None:
        if task_name == "":
            raise ValueError("task name must not be empty")
        if task_name in self._handlers:
            raise ValueError(f"task handler already registered: {task_name}")
        self._handlers[task_name] = handler

    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> HandlerOutcome | None:
        handler = self._handlers.get(task.name, self._default_handler)
        if handler is None:
            raise TaskHandlerNotRegisteredError(task.name)
        return await handler.execute(task, trace_context)


__all__ = ["TaskHandlerNotRegisteredError", "TaskHandlerRegistry"]
