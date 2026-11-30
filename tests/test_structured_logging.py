import json
import logging
from io import StringIO

from app.observability.logging import (
    JsonFormatter,
    bind_log_context,
    get_log_context,
)


def test_json_formatter_combines_context_and_event_fields() -> None:
    output = StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("structured-log-test")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)

    with bind_log_context(request_id="req-123", trace_id="trace-123"):
        logger.info(
            "Task submitted",
            extra={"event": "task.submitted", "task_id": "task-123"},
        )

    payload = json.loads(output.getvalue())
    assert payload["level"] == "INFO"
    assert payload["logger"] == "structured-log-test"
    assert payload["message"] == "Task submitted"
    assert payload["event"] == "task.submitted"
    assert payload["request_id"] == "req-123"
    assert payload["trace_id"] == "trace-123"
    assert payload["task_id"] == "task-123"


def test_log_context_is_nested_and_restored() -> None:
    assert get_log_context() == {}


def test_json_formatter_recursively_redacts_credentials_but_keeps_token_counts(
) -> None:
    output = StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("redacted-log-test")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)

    logger.info(
        "LLM request prepared",
        extra={
            "event": "llm.request_prepared",
            "request": {
                "headers": {
                    "Authorization": "Bearer secret-value",
                    "Content-Type": "application/json",
                },
                "credentials": [
                    {"access-token": "secret-token"},
                ],
            },
            "input_tokens": 120,
            "total_tokens": 150,
        },
    )

    payload = json.loads(output.getvalue())
    assert payload["request"]["headers"] == {
        "Authorization": "[REDACTED]",
        "Content-Type": "application/json",
    }
    assert payload["request"]["credentials"] == "[REDACTED]"
    assert payload["input_tokens"] == 120
    assert payload["total_tokens"] == 150
    with bind_log_context(request_id="req-123"):
        assert get_log_context() == {"request_id": "req-123"}
        with bind_log_context(trace_id="trace-123"):
            assert get_log_context() == {
                "request_id": "req-123",
                "trace_id": "trace-123",
            }
        assert get_log_context() == {"request_id": "req-123"}
    assert get_log_context() == {}
