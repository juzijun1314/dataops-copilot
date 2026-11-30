from pathlib import Path

from alembic import command
from alembic.config import Config
from celery import Celery
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.propagate import inject
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from app.main import create_app
from app.observability.otel import build_tracer_provider


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_fastapi_auto_instrumentation_exports_server_span(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'otel.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider("otel-test-service", exporter)

    with TestClient(
        create_app(
            database_url=database_url,
            otel_tracer_provider=provider,
        )
    ) as client:
        response = client.get("/tasks")

    assert response.status_code == 200
    spans = exporter.get_finished_spans()
    server_span = next(span for span in spans if span.kind.name == "SERVER")
    assert server_span.name == "GET /tasks"
    assert server_span.attributes["http.method"] == "GET"
    assert server_span.attributes["http.status_code"] == 200
    assert server_span.resource.attributes["service.name"] == "otel-test-service"
    provider.shutdown()


def test_batch_processor_flushes_spans_to_exporter() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider(
        "batch-test-service",
        exporter,
        batch=True,
    )
    tracer = provider.get_tracer("batch-test")

    with tracer.start_as_current_span("batched-operation"):
        pass

    assert provider.force_flush(timeout_millis=5_000)
    assert [span.name for span in exporter.get_finished_spans()] == [
        "batched-operation"
    ]
    provider.shutdown()


def test_celery_instrumentation_continues_propagated_trace() -> None:
    celery_app = Celery(
        "otel-eager-test",
        broker="memory://",
        backend="cache+memory://",
    )
    celery_app.conf.task_always_eager = True
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider("celery-trace-test", exporter)
    tracer = provider.get_tracer("celery-test")
    instrumentor = CeleryInstrumentor()
    instrumentor.instrument(tracer_provider=provider)

    @celery_app.task(name="otel.observed_task")
    def observed_task() -> str:
        with tracer.start_as_current_span("task.execute"):
            return "ok"

    try:
        with tracer.start_as_current_span("outbox.publish") as producer:
            headers: dict[str, str] = {}
            inject(headers)
            expected_trace_id = producer.get_span_context().trace_id
            assert observed_task.apply_async(headers=headers).get() == "ok"

        spans = {span.name: span for span in exporter.get_finished_spans()}
        consumer = spans["run/otel.observed_task"]
        business = spans["task.execute"]
        producer = spans["outbox.publish"]
        assert consumer.context.trace_id == expected_trace_id
        assert business.context.trace_id == expected_trace_id
        assert consumer.parent.span_id == producer.context.span_id
        assert business.parent.span_id == consumer.context.span_id
    finally:
        instrumentor.uninstrument()
        provider.shutdown()
