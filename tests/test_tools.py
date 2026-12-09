import asyncio

import pytest
from pydantic import BaseModel, Field
from app.clients.llm_client import LLMToolCall

from app.agents.tools import (
    RegisteredTool,
    ToolArgumentsError,
    ToolExecutionError,
    ToolTimeoutError,
    ToolNotFoundError,
    ToolNotAllowedError,
    ToolRegistry,
    redact_sensitive,
)


def test_sensitive_fields_are_redacted_recursively() -> None:
    assert redact_sensitive(
        {
            "task_id": "task-1",
            "authorization": "Bearer secret",
            "nested": {"api_key": "key", "safe": "value"},
        }
    ) == {
        "task_id": "task-1",
        "authorization": "[REDACTED]",
        "nested": {"api_key": "[REDACTED]", "safe": "value"},
    }


class GetTaskStatusArguments(BaseModel):
    task_id: str = Field(min_length=1)


def run_async(coro):
    return asyncio.run(coro)


def create_get_task_status_tool() -> RegisteredTool:
    async def get_task_status(arguments: BaseModel) -> dict[str, object]:
        assert isinstance(arguments, GetTaskStatusArguments)
        return {"task_id": arguments.task_id, "status": "FAILED"}

    return RegisteredTool(
        name="get_task_status",
        description="Get the current status of a task",
        arguments_model=GetTaskStatusArguments,
        handler=get_task_status,
    )


def test_registry_builds_llm_definitions_from_argument_models() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    definitions = registry.definitions()

    assert len(definitions) == 1
    assert definitions[0].name == "get_task_status"
    assert definitions[0].input_schema == (
        GetTaskStatusArguments.model_json_schema()
    )


def test_registry_filters_definitions_by_allowed_tool_names() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    definitions = registry.definitions(allowed_tool_names=set())

    assert definitions == []


def test_registry_validates_arguments_and_executes_handler() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    result = run_async(
        registry.execute(
            LLMToolCall(
                name="get_task_status",
                arguments={"task_id": "task-123"},
            )
        )
    )

    assert result.name == "get_task_status"
    assert result.output == {"task_id": "task-123", "status": "FAILED"}


def test_registry_rejects_invalid_tool_arguments() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    with pytest.raises(ToolArgumentsError, match="get_task_status") as exc_info:
        run_async(
            registry.execute(
                LLMToolCall(name="get_task_status", arguments={})
            )
        )

    assert exc_info.value.details[0]["location"] == ["task_id"]
    assert exc_info.value.details[0]["type"] == "missing"


def test_registry_rejects_unregistered_tool() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    with pytest.raises(ToolNotFoundError, match="delete_task"):
        run_async(
            registry.execute(
                LLMToolCall(name="delete_task", arguments={})
            )
        )


def test_registry_rejects_registered_but_unauthorized_tool() -> None:
    registry = ToolRegistry([create_get_task_status_tool()])

    with pytest.raises(ToolNotAllowedError, match="not allowed"):
        run_async(
            registry.execute(
                LLMToolCall(
                    name="get_task_status",
                    arguments={"task_id": "task-123"},
                ),
                allowed_tool_names=set(),
            )
        )


def test_registry_preserves_timeout_semantics_for_retry_safe_tool() -> None:
    async def failing_handler(_arguments: BaseModel) -> dict[str, object]:
        raise TimeoutError("task service timed out")

    registry = ToolRegistry(
        [
            RegisteredTool(
                name="get_task_status",
                description="Get the current status of a task",
                arguments_model=GetTaskStatusArguments,
                handler=failing_handler,
                retry_safe=True,
            )
        ]
    )

    with pytest.raises(ToolTimeoutError, match="get_task_status") as exc_info:
        run_async(
            registry.execute(
                LLMToolCall(
                    name="get_task_status",
                    arguments={"task_id": "task-123"},
                )
            )
        )

    assert isinstance(exc_info.value.__cause__, TimeoutError)
    assert exc_info.value.retryable is True


def test_timeout_is_not_retryable_for_a_write_tool() -> None:
    async def timing_out_handler(_arguments: BaseModel) -> dict[str, object]:
        raise TimeoutError("write outcome is unknown")

    registry = ToolRegistry(
        [
            RegisteredTool(
                name="unsafe_write",
                description="A write that must not be replayed blindly",
                arguments_model=GetTaskStatusArguments,
                handler=timing_out_handler,
                retry_safe=False,
            )
        ]
    )

    with pytest.raises(ToolTimeoutError) as exc_info:
        run_async(
            registry.execute(
                LLMToolCall(
                    name="unsafe_write",
                    arguments={"task_id": "task-123"},
                )
            )
        )

    assert exc_info.value.retryable is False


def test_registry_only_propagates_retryability_for_retry_safe_tools() -> None:
    class TemporaryDependencyError(Exception):
        retryable = True
        retry_after_seconds = 3.0

    async def failing_handler(_arguments: BaseModel) -> dict[str, object]:
        raise TemporaryDependencyError("temporarily unavailable")

    def execute(retry_safe: bool) -> ToolExecutionError:
        registry = ToolRegistry(
            [
                RegisteredTool(
                    name="get_task_status",
                    description="Get the current status of a task",
                    arguments_model=GetTaskStatusArguments,
                    handler=failing_handler,
                    retry_safe=retry_safe,
                )
            ]
        )
        with pytest.raises(ToolExecutionError) as exc_info:
            run_async(
                registry.execute(
                    LLMToolCall(
                        name="get_task_status",
                        arguments={"task_id": "task-123"},
                    )
                )
            )
        return exc_info.value

    safe_error = execute(retry_safe=True)
    unsafe_error = execute(retry_safe=False)

    assert safe_error.retryable is True
    assert safe_error.retry_after_seconds == 3.0
    assert unsafe_error.retryable is False
    assert unsafe_error.retry_after_seconds is None


def test_registry_rejects_duplicate_tool_names() -> None:
    tool = create_get_task_status_tool()

    with pytest.raises(ValueError, match="already registered"):
        ToolRegistry([tool, tool])
