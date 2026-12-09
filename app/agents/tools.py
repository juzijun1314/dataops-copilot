from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from app.clients.llm_client import LLMToolCall, LLMToolDefinition
from app.observability.models import TraceContext


_SENSITIVE_KEY_PARTS = (
    "authorization",
    "api_key",
    "apikey",
    "access_token",
    "password",
    "secret",
    "credential",
)


def redact_sensitive(value: Any) -> Any:
    """Return a JSON-like copy with credential-shaped fields redacted."""

    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if any(part in str(key).casefold() for part in _SENSITIVE_KEY_PARTS)
                else redact_sensitive(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return [redact_sensitive(item) for item in value]
    return value


class ToolErrorCode(StrEnum):
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    NOT_FOUND = "NOT_FOUND"
    NOT_ALLOWED = "NOT_ALLOWED"
    TIMEOUT = "TIMEOUT"
    EXECUTION_FAILED = "EXECUTION_FAILED"


class ToolErrorDetail(BaseModel):
    code: ToolErrorCode
    message: str = Field(min_length=1)
    retryable: bool = False
    model_recoverable: bool = False
    retry_after_seconds: float | None = Field(default=None, ge=0)
    details: list[dict[str, Any]] = Field(default_factory=list)


class ToolNotFoundError(Exception):
    def __init__(self, tool_name: str) -> None:
        self.tool_name = tool_name
        super().__init__(f"Tool is not registered: {tool_name}")


class ToolNotAllowedError(Exception):
    def __init__(self, tool_name: str) -> None:
        self.tool_name = tool_name
        super().__init__(f"Tool is not allowed for this agent: {tool_name}")


class ToolArgumentsError(Exception):
    def __init__(
        self,
        tool_name: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        self.tool_name = tool_name
        self.details = list(details or [])
        super().__init__(f"Tool arguments are invalid: {tool_name}")


class ToolExecutionError(Exception):
    def __init__(
        self,
        tool_name: str,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.tool_name = tool_name
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Tool execution failed: {tool_name}")


class ToolTimeoutError(ToolExecutionError):
    def __init__(
        self,
        tool_name: str,
        *,
        retryable: bool,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            tool_name,
            retryable=retryable,
            retry_after_seconds=retry_after_seconds,
        )
        self.args = (f"Tool execution timed out: {tool_name}",)


class ToolResult(BaseModel):
    name: str
    output: dict[str, Any]


def tool_error_result(
    tool_name: str,
    error: ToolErrorDetail,
) -> ToolResult:
    return ToolResult(
        name=tool_name,
        output={"ok": False, "error": error.model_dump(mode="json")},
    )


class ToolExecutionContext(BaseModel):
    """Backend-only metadata propagated to a tool execution.

    This context is deliberately separate from the arguments selected by the
    model: it must not become part of the tool schema exposed to the LLM.
    """

    trace_context: TraceContext | None = None
    user_id: str | None = None
    approval_granted: bool = False
    operation_id: str | None = None


class ToolProvider(Protocol):
    """The tool operations required by an Agent, regardless of tool location."""

    def definitions(
        self,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
    ) -> list[LLMToolDefinition]: ...

    async def execute(
        self,
        tool_call: LLMToolCall,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
        execution_context: ToolExecutionContext | None = None,
    ) -> ToolResult: ...


ToolHandler = Callable[[BaseModel], Awaitable[dict[str, Any]]]
ContextualToolHandler = Callable[
    [BaseModel, ToolExecutionContext],
    Awaitable[dict[str, Any]],
]


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    arguments_model: type[BaseModel]
    handler: ToolHandler | None = None
    contextual_handler: ContextualToolHandler | None = None
    retry_safe: bool = False

    def __post_init__(self) -> None:
        if (self.handler is None) == (self.contextual_handler is None):
            raise ValueError(
                "RegisteredTool requires exactly one handler or contextual_handler"
            )

    def to_llm_definition(self) -> LLMToolDefinition:
        return LLMToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.arguments_model.model_json_schema(),
        )


class ToolRegistry:
    def __init__(self, tools: list[RegisteredTool]) -> None:
        self._tools: dict[str, RegisteredTool] = {}
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"Tool is already registered: {tool.name}")
            self._tools[tool.name] = tool

    def definitions(
        self,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
    ) -> list[LLMToolDefinition]:
        return [
            tool.to_llm_definition()
            for tool in self._tools.values()
            if allowed_tool_names is None or tool.name in allowed_tool_names
        ]

    async def execute(
        self,
        tool_call: LLMToolCall,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
        execution_context: ToolExecutionContext | None = None,
    ) -> ToolResult:
        if (
            allowed_tool_names is not None
            and tool_call.name not in allowed_tool_names
        ):
            raise ToolNotAllowedError(tool_call.name)
        tool = self._tools.get(tool_call.name)
        if tool is None:
            raise ToolNotFoundError(tool_call.name)

        try:
            arguments = tool.arguments_model.model_validate(tool_call.arguments)
        except ValidationError as exc:
            raise ToolArgumentsError(
                tool.name,
                details=[
                    {
                        "location": list(item["loc"]),
                        "message": item["msg"],
                        "type": item["type"],
                    }
                    for item in exc.errors()
                ],
            ) from exc

        try:
            if tool.contextual_handler is not None:
                output = await tool.contextual_handler(
                    arguments,
                    execution_context or ToolExecutionContext(),
                )
            else:
                if tool.handler is None:  # guarded by RegisteredTool.__post_init__
                    raise RuntimeError("registered tool has no handler")
                output = await tool.handler(arguments)
        except Exception as exc:
            timed_out = isinstance(exc, TimeoutError)
            retryable = tool.retry_safe and (
                timed_out or bool(getattr(exc, "retryable", False))
            )
            retry_after_seconds = (
                getattr(exc, "retry_after_seconds", None)
                if retryable
                else None
            )
            error_type = ToolTimeoutError if timed_out else ToolExecutionError
            raise error_type(
                tool.name,
                retryable=retryable,
                retry_after_seconds=retry_after_seconds,
            ) from exc

        return ToolResult(name=tool.name, output=output)
