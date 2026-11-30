from contextlib import AsyncExitStack
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.agents.mcp import MCPCallToolResult, MCPTool


class StdioMCPClient:
    """Owns one stdio MCP server process and its initialized session."""

    def __init__(
        self,
        command: str,
        args: list[str],
        cwd: str | Path,
    ) -> None:
        self._server_parameters = StdioServerParameters(
            command=command,
            args=args,
            cwd=cwd,
        )
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> Self:
        exit_stack = AsyncExitStack()
        try:
            read_stream, write_stream = await exit_stack.enter_async_context(
                stdio_client(self._server_parameters)
            )
            session = await exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await session.initialize()
        except BaseException:
            await exit_stack.aclose()
            raise

        self._exit_stack = exit_stack
        self._session = session
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._exit_stack is not None:
            await self._exit_stack.aclose()
        self._exit_stack = None
        self._session = None

    async def list_tools(self) -> list[MCPTool]:
        session = self._require_session()
        result = await session.list_tools()
        return [
            MCPTool(
                name=tool.name,
                description=tool.description or tool.title or tool.name,
                input_schema=tool.input_schema,
            )
            for tool in result.tools
        ]

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> MCPCallToolResult:
        session = self._require_session()
        result = await session.call_tool(name, arguments)
        return MCPCallToolResult(
            content=[
                item.model_dump(by_alias=True, exclude_none=True)
                for item in result.content
            ],
            is_error=result.is_error,
        )

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("StdioMCPClient must be used as an async context manager")
        return self._session
