from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)


def build_tracer_provider(
    service_name: str,
    exporter: SpanExporter | None = None,
    *,
    batch: bool = False,
) -> TracerProvider:
    """Build an app-owned OTel provider; tests may inject an in-memory exporter."""
    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name})
    )
    if exporter is not None:
        processor = (
            BatchSpanProcessor(exporter)
            if batch
            else SimpleSpanProcessor(exporter)
        )
        provider.add_span_processor(processor)
    return provider


def build_configured_tracer_provider(
    service_name: str,
    traces_endpoint: str,
) -> TracerProvider:
    if traces_endpoint == "":
        return build_tracer_provider(service_name)
    exporter = OTLPSpanExporter(endpoint=traces_endpoint)
    return build_tracer_provider(service_name, exporter, batch=True)
