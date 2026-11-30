from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.agents.tools import (
    ToolExecutionContext,
    ToolExecutionError,
    ToolNotAllowedError,
    ToolNotFoundError,
    ToolResult,
)
from app.clients.llm_client import LLMToolCall, LLMToolDefinition


class MCPTool(BaseModel):
    """A tool definition discovered from an MCP server."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]


class MCPCallToolResult(BaseModel):
    """The transport-independent result of MCP's tools/call operation."""

    content: list[dict[str, Any]]
    is_error: bool = False


class MCPClient(Protocol):
    """The small part of an MCP client that the Agent needs."""

    async def list_tools(self) -> list[MCPTool]: ...

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> MCPCallToolResult: ...


class MCPToolAdapter:
    """Adapts remotely discovered MCP tools to the Agent's tool types."""

    def __init__(self, client: MCPClient) -> None:
        self._client = client
        self._tools: dict[str, MCPTool] = {}
        self._definitions: list[LLMToolDefinition] | None = None

    async def refresh_definitions(self) -> list[LLMToolDefinition]:
        discovered_tools = await self._client.list_tools()
        tools_by_name: dict[str, MCPTool] = {}
        for tool in discovered_tools:
            if tool.name in tools_by_name:
                raise ValueError(f"MCP server returned duplicate tool: {tool.name}")
            tools_by_name[tool.name] = tool

        definitions = [
            LLMToolDefinition(
                name=tool.name,
                description=tool.description,
                input_schema=tool.input_schema,
            )
            for tool in discovered_tools
        ]
        self._tools = tools_by_name
        self._definitions = definitions
        return definitions

    def definitions(
        self,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
    ) -> list[LLMToolDefinition]:
        if self._definitions is None:
            raise RuntimeError(
                "MCP tool definitions have not been refreshed"
            )
        return [
            definition
            for definition in self._definitions
            if (
                allowed_tool_names is None
                or definition.name in allowed_tool_names
            )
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
        if tool_call.name not in self._tools:
            raise ToolNotFoundError(tool_call.name)

        try:
            result = await self._client.call_tool(
                tool_call.name,
                tool_call.arguments,
            )
        except Exception as exc:
            raise ToolExecutionError(tool_call.name) from exc

        if result.is_error:
            raise ToolExecutionError(tool_call.name)

        return ToolResult(
            name=tool_call.name,
            output={"content": result.content},
        )
