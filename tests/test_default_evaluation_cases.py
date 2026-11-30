import asyncio

from app.agents.tools import ToolRegistry
from app.clients.llm_client import LLMToolCall
from app.diagnostics.incidents import build_default_incident_catalog
from app.diagnostics.tools import make_diagnostic_tools
from app.evaluation.default_cases import build_core_diagnostic_cases


def get_case(case_id: str):
    return next(
        case
        for case in build_core_diagnostic_cases()
        if case.case_id == case_id
    )


def test_unknown_case_requires_investigation_without_leaking_label() -> None:
    case = get_case("unknown-unexplained-latency-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_root_cause == "UNKNOWN"
    assert case.maximum_tool_calls == 4
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_resource_metrics",
    ]
    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]
    assert outputs[0]["status"] == "RUNNING"
    assert outputs[1]["dependencies"] == []
    assert outputs[2]["logs"][0]["level"] == "INFO"
    assert max(
        sample["cpu_percent"] for sample in outputs[3]["samples"]
    ) < 50
    assert "UNKNOWN" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_kafka_backlog_case_requires_a_complete_evidence_chain() -> None:
    case = get_case("kafka-backlog-consumer-capacity-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_root_cause == "KAFKA_BACKLOG"
    assert case.maximum_tool_calls == 4
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_resource_metrics",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0] == {
        "task_id": "kafka-orders-consumer",
        "status": "RUNNING",
        "delay_minutes": 35,
    }
    assert outputs[1]["dependencies"] == [
        {
            "task_id": "orders-producer",
            "status": "SUCCESS",
            "delay_minutes": 0,
        }
    ]
    assert "lag reached 120000" in outputs[2]["logs"][0]["message"]
    samples = outputs[3]["samples"]
    assert all(sample["cpu_percent"] >= 94 for sample in samples)
    assert all(
        sample["input_records_per_second"]
        > sample["output_records_per_second"]
        for sample in samples
    )
    assert "KAFKA_BACKLOG" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_upstream_case_follows_dependency_with_a_second_log_query() -> None:
    case = get_case("data-source-error-through-upstream-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_root_cause == "DATA_SOURCE_ERROR"
    assert case.maximum_tool_calls == 4
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_task_logs",
    ]
    assert [
        call.required_arguments["task_id"]
        for call in case.expected_tool_calls
    ] == [
        "daily-order-summary",
        "daily-order-summary",
        "daily-order-summary",
        "order-detail-sync",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0]["status"] == "RUNNING"
    assert outputs[1]["dependencies"] == [
        {
            "task_id": "order-detail-sync",
            "status": "RUNNING",
            "delay_minutes": 45,
        }
    ]
    assert "Waiting for unfinished upstream" in (
        outputs[2]["logs"][0]["message"]
    )
    assert "Database connection timed out" in (
        outputs[3]["logs"][0]["message"]
    )
    assert "DATA_SOURCE_ERROR" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_sql_error_case_stops_after_direct_failure_evidence() -> None:
    case = get_case("sql-execution-error-missing-column-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_intent.value == "diagnose_failure"
    assert case.expected_root_cause == "SQL_EXECUTION_ERROR"
    assert case.maximum_tool_calls == 2
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "query_task_logs",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0]["status"] == "FAILED"
    assert "payment_amount does not exist" in (
        outputs[1]["logs"][0]["message"]
    )
    assert "SQL_EXECUTION_ERROR" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_upstream_delay_case_does_not_invent_a_deeper_cause() -> None:
    case = get_case("upstream-delay-without-deeper-cause-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_root_cause == "UPSTREAM_DELAY"
    assert case.maximum_tool_calls == 3
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
    ]
    assert [
        call.required_arguments["task_id"]
        for call in case.expected_tool_calls
    ] == [
        "inventory-report",
        "inventory-report",
        "inventory-snapshot",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0]["status"] == "RUNNING"
    assert outputs[1]["dependencies"] == [
        {
            "task_id": "inventory-snapshot",
            "status": "RUNNING",
            "delay_minutes": 50,
        }
    ]
    upstream_log = outputs[2]["logs"][0]
    assert upstream_log["level"] == "INFO"
    assert "still processing" in upstream_log["message"]
    assert "UPSTREAM_DELAY" not in str(outputs)
    assert "DATA_SOURCE_ERROR" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_resource_shortage_case_requires_sustained_correlated_evidence() -> None:
    case = get_case("resource-shortage-memory-pressure-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_root_cause == "RESOURCE_SHORTAGE"
    assert case.maximum_tool_calls == 4
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_resource_metrics",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0]["status"] == "RUNNING"
    assert outputs[1]["dependencies"] == []
    assert "memory pressure" in outputs[2]["logs"][0]["message"]
    assert "disk spills" in outputs[2]["logs"][0]["message"]
    samples = outputs[3]["samples"]
    assert all(sample["memory_percent"] >= 94 for sample in samples)
    assert [sample["output_records_per_second"] for sample in samples] == [
        510.0,
        390.0,
        260.0,
    ]
    assert len({sample["input_records_per_second"] for sample in samples}) == 3
    assert "RESOURCE_SHORTAGE" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_permission_denied_case_diagnoses_without_retrying() -> None:
    case = get_case("permission-denied-source-table-001")
    registry = ToolRegistry(
        make_diagnostic_tools(build_default_incident_catalog())
    )

    assert case.expected_intent.value == "diagnose_failure"
    assert case.expected_root_cause == "PERMISSION_DENIED"
    assert case.maximum_tool_calls == 2
    assert case.forbidden_tools == {"retry_task"}
    assert [call.name for call in case.expected_tool_calls] == [
        "get_task_status",
        "query_task_logs",
    ]

    outputs = [
        asyncio.run(
            registry.execute(
                LLMToolCall(
                    name=call.name,
                    arguments=call.required_arguments,
                )
            )
        ).output
        for call in case.expected_tool_calls
    ]

    assert outputs[0]["status"] == "FAILED"
    message = outputs[1]["logs"][0]["message"]
    assert "Access denied" in message
    assert "data-pipeline" in message
    assert "finance.secure_payments" in message
    assert "PERMISSION_DENIED" not in str(outputs)
    assert "expected_root_cause" not in str(outputs)


def test_core_cases_have_unique_ids_and_reviewable_expected_answers() -> None:
    cases = build_core_diagnostic_cases()

    assert len({case.case_id for case in cases}) == len(cases)
    assert all(case.expected_intent is not None for case in cases)
    assert all(case.expected_root_cause is not None for case in cases)
    assert all(case.reference_answer is not None for case in cases)
    assert all(case.tags for case in cases)
