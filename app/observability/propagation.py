from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry.context import Context
from opentelemetry.propagate import extract, inject


OTEL_CONTEXT_KEY = "_otel_context"


def inject_current_trace_context(payload: dict[str, Any]) -> dict[str, Any]:
    """Copy W3C propagation fields into durable message data when available."""
    carrier: dict[str, str] = {}
    inject(carrier)
    if not carrier:
        return dict(payload)
    return {**payload, OTEL_CONTEXT_KEY: carrier}


def propagation_headers(payload: dict[str, Any]) -> dict[str, str]:
    carrier = payload.get(OTEL_CONTEXT_KEY)
    if not isinstance(carrier, dict):
        return {}
    return {
        key: value
        for key, value in carrier.items()
        if isinstance(key, str) and isinstance(value, str)
    }


@contextmanager
def restore_trace_context(payload: dict[str, Any]) -> Iterator[None]:
    """Temporarily restore context persisted by an Outbox producer."""
    normalized = propagation_headers(payload)
    if not normalized:
        yield
        return
    restored = extract(normalized, context=Context())
    token = otel_context.attach(restored)
    try:
        yield
    finally:
        otel_context.detach(token)
