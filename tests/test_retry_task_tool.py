import asyncio

import pytest

from app.agents.tools import ToolExecutionContext, ToolExecutionError, ToolRegistry
from app.clients.llm_client import LLMToolCall
from app.diagnostics.incidents import build_default_incident_catalog
from app.diagnostics.tools import (
    RetryTaskAuthorizationError,
    make_retry_task_tool,
)
from app.security.authorization import InMemoryAuthorizationService
from app.security.audit import InMemoryToolAuditRepository, ToolAuditStatus


def execute_retry(
    registry: ToolRegistry,
    *,
    operation_id: str,
    actor_id: str = "operator-1",
):
    return asyncio.run(
        registry.execute(
            LLMToolCall(
                name="retry_task",
                arguments={
                    "task_id": "daily-revenue",
                    "reason": "Schema has been repaired",
                },
            ),
            execution_context=ToolExecutionContext(
                user_id=actor_id,
                approval_granted=True,
                operation_id=operation_id,
            ),
        )
    )


def test_retry_task_checks_live_permission_and_is_idempotent() -> None:
    catalog = build_default_incident_catalog()
    authorization = InMemoryAuthorizationService()
    authorization.grant("operator-1", "task:retry")
    audit_repository = InMemoryToolAuditRepository()
    registry = ToolRegistry(
        [make_retry_task_tool(catalog, authorization, audit_repository)]
    )

    first = execute_retry(registry, operation_id="approved-operation-1")
    duplicate = execute_retry(registry, operation_id="approved-operation-1")

    assert first == duplicate
    assert first.output["retry_number"] == 1
    assert first.output["status"] == "QUEUED"
    audit = audit_repository.get("approved-operation-1")
    assert audit is not None
    assert audit.status is ToolAuditStatus.SUCCEEDED
    assert audit.actor_id == "operator-1"
    assert audit.resource_id == "daily-revenue"
    assert audit.finished_at is not None

    authorization.revoke("operator-1", "task:retry")
    with pytest.raises(ToolExecutionError) as captured:
        execute_retry(registry, operation_id="approved-operation-2")

    assert isinstance(captured.value.__cause__, RetryTaskAuthorizationError)
    assert captured.value.retryable is False


def test_retry_tool_schema_does_not_expose_trusted_context_fields() -> None:
    registry = ToolRegistry(
        [
            make_retry_task_tool(
                build_default_incident_catalog(),
                InMemoryAuthorizationService(),
                InMemoryToolAuditRepository(),
            )
        ]
    )

    schema = registry.definitions()[0].input_schema

    assert set(schema["properties"]) == {"task_id", "reason"}
    assert "approved" not in schema["properties"]
    assert "user_id" not in schema["properties"]
    assert "operation_id" not in schema["properties"]


def test_retry_task_records_failed_side_effect_attempt() -> None:
    authorization = InMemoryAuthorizationService()
    authorization.grant("operator-1", "task:retry")
    audit_repository = InMemoryToolAuditRepository()
    registry = ToolRegistry(
        [
            make_retry_task_tool(
                build_default_incident_catalog(),
                authorization,
                audit_repository,
            )
        ]
    )

    with pytest.raises(ToolExecutionError):
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name="retry_task",
                    arguments={"task_id": "kafka-orders-consumer"},
                ),
                execution_context=ToolExecutionContext(
                    user_id="operator-1",
                    approval_granted=True,
                    operation_id="failed-operation-1",
                ),
            )
        )

    audit = audit_repository.get("failed-operation-1")
    assert audit is not None
    assert audit.status is ToolAuditStatus.FAILED
    assert audit.error_type == "IncidentNotRetryableError"
    assert audit.finished_at is not None
