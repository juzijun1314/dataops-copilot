from datetime import timedelta
from collections.abc import Awaitable
from typing import TypeVar

from pydantic import BaseModel, Field

from app.agents.tools import RegisteredTool, ToolExecutionContext
from app.diagnostics.incidents import IncidentProvider, SyntheticIncident
from app.security.authorization import AuthorizationService
from app.security.audit import (
    ToolAuditRecord,
    ToolAuditRepository,
    ToolAuditStatus,
)


class TaskEvidenceArguments(BaseModel):
    task_id: str = Field(min_length=1)


class ResourceMetricsArguments(TaskEvidenceArguments):
    lookback_minutes: int = Field(default=15, ge=1, le=120)


class RetryTaskArguments(TaskEvidenceArguments):
    reason: str | None = Field(default=None, min_length=1, max_length=500)


class RetryTaskAuthorizationError(Exception):
    pass


class RetryTaskApprovalError(Exception):
    pass


class RetryTaskContextError(Exception):
    pass


def make_diagnostic_tools(
    provider: IncidentProvider,
    resource_authorization: AuthorizationService | None = None,
) -> list[RegisteredTool]:
    async def load(task_id: str, context: ToolExecutionContext) -> SyntheticIncident:
        if resource_authorization is not None and context.user_id is not None:
            allowed = await resource_authorization.is_allowed(
                context.user_id,
                f"task:read:{task_id}",
            )
            if not allowed:
                allowed = await resource_authorization.is_allowed(
                    context.user_id,
                    "task:read",
                )
            if not allowed:
                raise PermissionError("actor cannot read this task resource")
        return await _maybe_await(provider.get(task_id))

    async def get_task_status(
        arguments: BaseModel,
        context: ToolExecutionContext,
    ) -> dict:
        parsed = TaskEvidenceArguments.model_validate(arguments)
        incident = await load(parsed.task_id, context)
        return {
            "task_id": incident.task_id,
            "status": incident.status.value,
            "delay_minutes": incident.delay_minutes,
        }

    async def get_dependencies(arguments: BaseModel, context: ToolExecutionContext) -> dict:
        parsed = TaskEvidenceArguments.model_validate(arguments)
        incident = await load(parsed.task_id, context)
        return {
            "task_id": incident.task_id,
            "dependencies": [
                dependency.model_dump(mode="json")
                for dependency in incident.dependencies
            ],
        }

    async def query_task_logs(arguments: BaseModel, context: ToolExecutionContext) -> dict:
        parsed = TaskEvidenceArguments.model_validate(arguments)
        incident = await load(parsed.task_id, context)
        return {
            "task_id": incident.task_id,
            "logs": [entry.model_dump(mode="json") for entry in incident.logs],
        }

    async def query_resource_metrics(arguments: BaseModel, context: ToolExecutionContext) -> dict:
        parsed = ResourceMetricsArguments.model_validate(arguments)
        incident = await load(parsed.task_id, context)
        if not incident.resource_metrics:
            return {
                "task_id": incident.task_id,
                "lookback_minutes": parsed.lookback_minutes,
                "samples": [],
            }
        window_end = max(
            sample.timestamp for sample in incident.resource_metrics
        )
        window_start = window_end - timedelta(
            minutes=parsed.lookback_minutes
        )
        samples = [
            sample
            for sample in incident.resource_metrics
            if window_start <= sample.timestamp <= window_end
        ]
        return {
            "task_id": incident.task_id,
            "lookback_minutes": parsed.lookback_minutes,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "samples": [sample.model_dump(mode="json") for sample in samples],
        }

    return [
        RegisteredTool(
            name="get_task_status",
            description="Get the current status and delay of a data task",
            arguments_model=TaskEvidenceArguments,
            contextual_handler=get_task_status,
            retry_safe=True,
        ),
        RegisteredTool(
            name="get_dependencies",
            description="Get upstream task dependencies and their status",
            arguments_model=TaskEvidenceArguments,
            contextual_handler=get_dependencies,
            retry_safe=True,
        ),
        RegisteredTool(
            name="query_task_logs",
            description="Query recent runtime log evidence for a data task",
            arguments_model=TaskEvidenceArguments,
            contextual_handler=query_task_logs,
            retry_safe=True,
        ),
        RegisteredTool(
            name="query_resource_metrics",
            description=(
                "Query recent CPU, memory, input, and output throughput samples"
            ),
            arguments_model=ResourceMetricsArguments,
            contextual_handler=query_resource_metrics,
            retry_safe=True,
        ),
    ]


def make_retry_task_tool(
    provider: IncidentProvider,
    authorization_service: AuthorizationService,
    audit_repository: ToolAuditRepository,
) -> RegisteredTool:
    async def retry_task(
        arguments: BaseModel,
        context: ToolExecutionContext,
    ) -> dict:
        parsed = RetryTaskArguments.model_validate(arguments)
        if context.user_id is None or context.operation_id is None:
            raise RetryTaskContextError(
                "authenticated actor and operation_id are required"
            )
        if not context.approval_granted:
            raise RetryTaskApprovalError("retry_task requires human approval")
        if not await authorization_service.is_allowed(
            context.user_id,
            "task:retry",
        ):
            raise RetryTaskAuthorizationError(
                "actor does not currently have task:retry permission"
            )
        audit_repository.start(
            ToolAuditRecord(
                operation_id=context.operation_id,
                actor_id=context.user_id,
                action="retry_task",
                resource_type="data_task",
                resource_id=parsed.task_id,
                trace_id=(
                    context.trace_context.trace_id
                    if context.trace_context is not None
                    else None
                ),
            )
        )
        try:
            result = await _maybe_await(
                provider.retry(parsed.task_id, context.operation_id)
            )
        except Exception as exc:
            audit_repository.finish(
                context.operation_id,
                ToolAuditStatus.FAILED,
                error_type=type(exc).__name__,
            )
            raise
        audit_repository.finish(
            context.operation_id,
            ToolAuditStatus.SUCCEEDED,
        )
        return result.model_dump(mode="json")

    return RegisteredTool(
        name="retry_task",
        description="Retry a failed data task after authorization and approval",
        arguments_model=RetryTaskArguments,
        contextual_handler=retry_task,
        retry_safe=False,
    )


Result = TypeVar("Result")


async def _maybe_await(value: Result | Awaitable[Result]) -> Result:
    if isinstance(value, Awaitable):
        return await value
    return value


__all__ = [
    "ResourceMetricsArguments",
    "RetryTaskArguments",
    "RetryTaskApprovalError",
    "RetryTaskAuthorizationError",
    "RetryTaskContextError",
    "TaskEvidenceArguments",
    "make_diagnostic_tools",
    "make_retry_task_tool",
]
