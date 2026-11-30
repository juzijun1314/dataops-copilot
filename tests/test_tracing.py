import asyncio
from uuid import uuid4

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from app.observability.models import SpanRecord, SpanStatus, TraceContext
from app.observability.logging import bind_log_context, get_log_context
from app.observability.tracing import InMemorySpanRepository, Tracer
from app.observability.otel import build_tracer_provider


def run_async(coro):
    return asyncio.run(coro)


def make_context() -> TraceContext:
    return TraceContext(trace_id="trace-123", attempt_id=uuid4())


def test_tracer_records_success_and_builds_child_context() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)
    root_context = make_context()

    async def operation() -> None:
        async with tracer.span(
            "llm.request",
            root_context,
            {"llm.model": "test-model"},
        ) as scope:
            assert scope.context.trace_id == root_context.trace_id
            assert scope.context.attempt_id == root_context.attempt_id
            assert scope.context.parent_span_id == scope.span_id
            scope.set_attributes(
                {
                    "llm.input_tokens": 120,
                    "llm.output_tokens": 30,
                    "llm.total_tokens": 150,
                }
            )

    run_async(operation())

    assert len(repository.spans) == 1
    span = repository.spans[0]
    assert span.status is SpanStatus.SUCCESS
    assert span.parent_span_id is None
    assert span.attributes == {
        "llm.model": "test-model",
        "llm.input_tokens": 120,
        "llm.output_tokens": 30,
        "llm.total_tokens": 150,
    }
    assert span.duration_ms >= 0


def test_tracer_records_error_and_preserves_business_exception() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)

    async def operation() -> None:
        async with tracer.span("tool.execute", make_context()):
            raise RuntimeError("tool failed")

    with pytest.raises(RuntimeError, match="tool failed"):
        run_async(operation())

    span = repository.spans[0]
    assert span.status is SpanStatus.ERROR
    assert span.error_type == "RuntimeError"
    assert span.error_message == "tool failed"


def test_failed_request_can_finish_without_unknown_token_attributes() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)

    async def operation() -> None:
        async with tracer.span(
            "llm.request",
            make_context(),
            {"llm.model": "test-model"},
        ):
            raise TimeoutError("model timed out")

    with pytest.raises(TimeoutError, match="model timed out"):
        run_async(operation())

    span = repository.spans[0]
    assert span.attributes == {"llm.model": "test-model"}
    assert "llm.total_tokens" not in span.attributes
    assert span.duration_ms >= 0


def test_scope_can_mark_handled_business_failure_as_error() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)

    async def operation() -> str:
        async with tracer.span("task.execute", make_context()) as scope:
            scope.set_status(SpanStatus.ERROR)
            return "failed-result"

    assert run_async(operation()) == "failed-result"
    assert repository.spans[0].status is SpanStatus.ERROR


def test_span_persistence_failure_does_not_change_business_result() -> None:
    class FailingRepository:
        def start(self, span: SpanRecord) -> None:
            raise RuntimeError("observability database unavailable")

        def finish(self, span: SpanRecord) -> None:
            raise RuntimeError("observability database unavailable")

    tracer = Tracer(FailingRepository())

    async def operation() -> str:
        async with tracer.span("agent.run", make_context()):
            return "answer"

    assert run_async(operation()) == "answer"


def test_span_persistence_failure_does_not_mask_business_exception() -> None:
    class FailingRepository:
        def start(self, span: SpanRecord) -> None:
            raise RuntimeError("observability database unavailable")

        def finish(self, span: SpanRecord) -> None:
            raise RuntimeError("observability database unavailable")

    tracer = Tracer(FailingRepository())

    async def operation() -> None:
        async with tracer.span("agent.run", make_context()):
            raise ValueError("business failure")

    with pytest.raises(ValueError, match="business failure"):
        run_async(operation())


def test_repository_observes_running_span_before_operation_finishes() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)

    async def operation() -> None:
        async with tracer.span("tool.execute", make_context()):
            assert len(repository.spans) == 1
            running_span = repository.spans[0]
            assert running_span.status is SpanStatus.RUNNING
            assert running_span.ended_at is None
            assert running_span.duration_ms is None

    run_async(operation())

    assert repository.spans[0].status is SpanStatus.SUCCESS
    assert repository.spans[0].ended_at is not None
    assert repository.spans[0].duration_ms is not None


def test_nested_spans_override_and_restore_log_span_id() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)
    root_context = make_context()
    observed: dict[str, str | None] = {}

    async def operation() -> None:
        with bind_log_context(task_id="task-123"):
            async with tracer.span("agent.run", root_context) as parent:
                observed["parent_before"] = get_log_context()["span_id"]
                async with tracer.span("llm.request", parent.context):
                    observed["child"] = get_log_context()["span_id"]
                observed["parent_after"] = get_log_context()["span_id"]
            observed["after"] = get_log_context().get("span_id")

    run_async(operation())

    parent, child = repository.spans
    assert observed == {
        "parent_before": parent.span_id,
        "child": child.span_id,
        "parent_after": parent.span_id,
        "after": None,
    }
    assert child.parent_span_id == parent.span_id
    assert get_log_context() == {}


def test_tracer_adapts_business_spans_to_opentelemetry() -> None:
    repository = InMemorySpanRepository()
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider("business-span-test", exporter)
    tracer = Tracer(
        repository,
        otel_tracer=provider.get_tracer("app.agent"),
    )
    root_context = make_context()

    async def operation() -> None:
        async with tracer.span("agent.run", root_context) as parent:
            async with tracer.span(
                "llm.request",
                parent.context,
                {"llm.model": "test-model"},
            ) as child:
                child.set_attribute("llm.total_tokens", 42)

    run_async(operation())

    spans = {span.name: span for span in exporter.get_finished_spans()}
    parent = spans["agent.run"]
    child = spans["llm.request"]
    assert child.context.trace_id == parent.context.trace_id
    assert child.parent.span_id == parent.context.span_id
    assert child.attributes["app.trace_id"] == root_context.trace_id
    assert child.attributes["app.attempt_id"] == str(root_context.attempt_id)
    assert child.attributes["llm.model"] == "test-model"
    assert child.attributes["llm.total_tokens"] == 42
    assert child.attributes["app.span.status"] == "SUCCESS"
    assert parent.resource.attributes["service.name"] == "business-span-test"
    provider.shutdown()


def test_handled_business_failure_sets_otel_span_error_status() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider("business-error-test", exporter)
    tracer = Tracer(
        InMemorySpanRepository(),
        otel_tracer=provider.get_tracer("app.agent"),
    )

    async def operation() -> None:
        async with tracer.span("task.execute", make_context()) as scope:
            scope.set_status(SpanStatus.ERROR)

    run_async(operation())

    [span] = exporter.get_finished_spans()
    assert span.status.status_code.name == "ERROR"
    assert span.attributes["app.span.status"] == "ERROR"
    provider.shutdown()
