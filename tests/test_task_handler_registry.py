import asyncio
from uuid import uuid4

import pytest

from app.observability.models import TraceContext
from app.tasks.handler_registry import (
    TaskHandlerNotRegisteredError,
    TaskHandlerRegistry,
)
from app.tasks.models import TaskCreate
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


class RecordingHandler:
    def __init__(self, label: str) -> None:
        self.label = label
        self.task_names: list[str] = []

    async def execute(self, task, trace_context):
        self.task_names.append(task.name)
        return None


def task_named(name: str):
    return TaskService(InMemoryTaskRepository()).create(
        TaskCreate(name=name)
    ).task


def execute(registry: TaskHandlerRegistry, task) -> None:
    asyncio.run(
        registry.execute(
            task,
            TraceContext(trace_id=task.trace_id, attempt_id=uuid4()),
        )
    )


def test_registry_routes_exact_task_type_and_preserves_default_handler() -> None:
    default = RecordingHandler("default")
    evaluation = RecordingHandler("evaluation")
    registry = TaskHandlerRegistry(default_handler=default)
    registry.register("evaluation.case", evaluation)

    execute(registry, task_named("evaluation.case"))
    execute(registry, task_named("diagnose-data-job"))

    assert evaluation.task_names == ["evaluation.case"]
    assert default.task_names == ["diagnose-data-job"]


def test_registry_rejects_duplicate_registration_and_missing_route() -> None:
    registry = TaskHandlerRegistry()
    handler = RecordingHandler("first")
    registry.register("evaluation.case", handler)

    with pytest.raises(ValueError, match="already registered"):
        registry.register("evaluation.case", handler)
    with pytest.raises(TaskHandlerNotRegisteredError):
        execute(registry, task_named("unknown"))
