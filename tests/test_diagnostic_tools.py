import asyncio

import pytest

from app.agents.tools import ToolArgumentsError, ToolExecutionError, ToolRegistry
from app.clients.llm_client import LLMToolCall
from app.diagnostics.incidents import build_default_incident_catalog
from app.diagnostics.tools import make_diagnostic_tools


def execute(registry: ToolRegistry, name: str, task_id: str):
    return asyncio.run(
        registry.execute(
            LLMToolCall(name=name, arguments={"task_id": task_id})
        )
    )


def execute_with_arguments(
    registry: ToolRegistry,
    name: str,
    arguments: dict,
):
    return asyncio.run(
        registry.execute(LLMToolCall(name=name, arguments=arguments))
    )


def test_diagnostic_tools_return_consistent_raw_evidence_without_label() -> None:
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    status = execute(registry, "get_task_status", "kafka-orders-consumer")
    dependencies = execute(
        registry,
        "get_dependencies",
        "kafka-orders-consumer",
    )
    logs = execute(registry, "query_task_logs", "kafka-orders-consumer")

    assert status.output == {
        "task_id": "kafka-orders-consumer",
        "status": "RUNNING",
        "delay_minutes": 35,
    }
    assert dependencies.output["dependencies"][0]["task_id"] == (
        "orders-producer"
    )
    upstream_status = execute(
        registry,
        "get_task_status",
        dependencies.output["dependencies"][0]["task_id"],
    )
    assert upstream_status.output["status"] == "SUCCESS"
    assert "lag reached 120000" in logs.output["logs"][0]["message"]
    assert "expected_root_cause" not in str(
        [status.output, dependencies.output, logs.output]
    )


def test_resource_metrics_returns_recent_time_series_window() -> None:
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    result = execute_with_arguments(
        registry,
        "query_resource_metrics",
        {"task_id": "kafka-orders-consumer", "lookback_minutes": 6},
    )

    assert result.output["lookback_minutes"] == 6
    assert len(result.output["samples"]) == 2
    assert [sample["cpu_percent"] for sample in result.output["samples"]] == [
        96.0,
        97.0,
    ]
    assert all(
        sample["input_records_per_second"]
        > sample["output_records_per_second"]
        for sample in result.output["samples"]
    )
    assert "expected_root_cause" not in str(result.output)


def test_unknown_synthetic_task_is_a_non_retryable_tool_error() -> None:
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    with pytest.raises(ToolExecutionError) as captured:
        execute(registry, "query_task_logs", "missing-task")

    assert captured.value.retryable is False


def test_resource_metrics_rejects_invalid_lookback_before_execution() -> None:
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    with pytest.raises(ToolArgumentsError):
        execute_with_arguments(
            registry,
            "query_resource_metrics",
            {"task_id": "kafka-orders-consumer", "lookback_minutes": 0},
        )
