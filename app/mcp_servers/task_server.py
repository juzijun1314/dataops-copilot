from typing import Literal

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel


class TaskStatus(BaseModel):
    task_id: str
    status: Literal["RUNNING", "SUCCESS", "FAILED"]


server = MCPServer(
    name="dataops-task-server",
    instructions="Provides read-only task diagnostic tools.",
)


@server.tool(
    description="Get the current status of a data task",
    structured_output=True,
)
async def get_task_status(task_id: str) -> TaskStatus:
    """Return deterministic teaching data for one task."""

    return TaskStatus(task_id=task_id, status="FAILED")


if __name__ == "__main__":
    server.run(transport="stdio")
