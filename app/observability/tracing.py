import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel
from opentelemetry.trace import Span as OtelSpan
from opentelemetry.trace import Status, StatusCode
from opentelemetry.trace import Tracer as OtelTracer

from app.observability.logging import bind_log_context
from app.observability.models import (
    SpanRecord,
    SpanStatus,
    TraceContext,
)


logger = logging.getLogger(__name__)


class SpanRepository(Protocol):
    def start(self, span: SpanRecord) -> None: ...

    def finish(self, span: SpanRecord) -> None: ...


class InMemorySpanRepository:
    def __init__(self) -> None:
        self._spans: dict[str, SpanRecord] = {}
        self._order: list[str] = []

    @property
    def spans(self) -> list[SpanRecord]:
        return [self._spans[span_id] for span_id in self._order]

    def start(self, span: SpanRecord) -> None:
        if span.span_id in self._spans:
            raise ValueError(f"span already exists: {span.span_id}")
        self._spans[span.span_id] = span
        self._order.append(span.span_id)

    def finish(self, span: SpanRecord) -> None:
        if span.span_id not in self._spans:
            self._order.append(span.span_id)
        self._spans[span.span_id] = span

    def abandon_running_for_attempt(
        self,
        attempt_id: UUID,
        ended_at: datetime,
    ) -> int:
        abandoned = 0
        for span_id in self._order:
            span = self._spans[span_id]
            if (
                span.attempt_id != attempt_id
                or span.status is not SpanStatus.RUNNING
            ):
                continue
            self._spans[span_id] = span.model_copy(
                update={
                    "status": SpanStatus.ERROR,
                    "ended_at": ended_at,
                    "duration_ms": max(
                        0.0,
                        (ended_at - span.started_at).total_seconds() * 1000,
                    ),
                    "attributes": {
                        **span.attributes,
                        "recovery.reason": "attempt_heartbeat_expired",
                    },
                    "error_type": "WorkerLostError",
                    "error_message": "task attempt heartbeat expired",
                }
            )
            abandoned += 1
        return abandoned


class SpanScope(BaseModel):
    span_id: str
    context: TraceContext
    attributes: dict[str, Any]
    status: SpanStatus | None = None

    def set_attribute(self, key: str, value: Any) -> None:
        if key == "":
            raise ValueError("span attribute key must not be empty")
        self.attributes[key] = value

    def set_attributes(self, attributes: dict[str, Any]) -> None:
        if any(key == "" for key in attributes):
            raise ValueError("span attribute keys must not be empty")
        self.attributes.update(attributes)

    def set_status(self, status: SpanStatus) -> None:
        self.status = status


class Tracer:
    def __init__(
        self,
        repository: SpanRepository,
        otel_tracer: OtelTracer | None = None,
    ) -> None:
        self._repository = repository
        self._otel_tracer = otel_tracer

    @asynccontextmanager
    async def span(
        self,
        name: str,
        context: TraceContext,
        attributes: dict[str, Any] | None = None,
    ) -> AsyncIterator[SpanScope]:
        if name == "":
            raise ValueError("span name must not be empty")

        span_id = uuid4().hex
        started_at = datetime.now(UTC).replace(tzinfo=None)
        started_counter = time.perf_counter()
        span_attributes = dict(attributes or {})
        scope = SpanScope(
            span_id=span_id,
            context=context.model_copy(
                update={"parent_span_id": span_id}
            ),
            attributes=span_attributes,
        )
        otel_span_scope = (
            self._otel_tracer.start_as_current_span(
                name,
                attributes=self._otel_attributes(
                    {
                        **span_attributes,
                        "app.trace_id": context.trace_id,
                        "app.attempt_id": str(context.attempt_id),
                        "app.span_id": span_id,
                        "app.parent_span_id": context.parent_span_id,
                    }
                ),
            )
            if self._otel_tracer is not None
            else nullcontext(None)
        )
        with otel_span_scope as otel_span, bind_log_context(
            trace_id=context.trace_id,
            attempt_id=str(context.attempt_id),
            span_id=span_id,
        ):
            self._start(
                SpanRecord(
                    trace_id=context.trace_id,
                    attempt_id=context.attempt_id,
                    span_id=span_id,
                    parent_span_id=context.parent_span_id,
                    name=name,
                    status=SpanStatus.RUNNING,
                    started_at=started_at,
                    attributes=dict(span_attributes),
                )
            )

            try:
                yield scope
            except asyncio.CancelledError as exc:
                self._finish_otel_span(
                    otel_span,
                    SpanStatus.CANCELLED,
                    scope.attributes,
                    exc,
                )
                self._finish(
                    name=name,
                    context=context,
                    span_id=span_id,
                    status=SpanStatus.CANCELLED,
                    started_at=started_at,
                    started_counter=started_counter,
                    attributes=scope.attributes,
                    error=exc,
                )
                raise
            except Exception as exc:
                self._finish_otel_span(
                    otel_span,
                    SpanStatus.ERROR,
                    scope.attributes,
                    exc,
                )
                self._finish(
                    name=name,
                    context=context,
                    span_id=span_id,
                    status=SpanStatus.ERROR,
                    started_at=started_at,
                    started_counter=started_counter,
                    attributes=scope.attributes,
                    error=exc,
                )
                raise
            else:
                final_status = scope.status or SpanStatus.SUCCESS
                self._finish_otel_span(
                    otel_span,
                    final_status,
                    scope.attributes,
                )
                self._finish(
                    name=name,
                    context=context,
                    span_id=span_id,
                    status=final_status,
                    started_at=started_at,
                    started_counter=started_counter,
                    attributes=scope.attributes,
                )

    @staticmethod
    def _otel_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
        converted: dict[str, Any] = {}
        for key, value in attributes.items():
            if value is None:
                continue
            if isinstance(value, (bool, str, int, float)):
                converted[key] = value
            elif isinstance(value, (list, tuple)) and all(
                isinstance(item, (bool, str, int, float)) for item in value
            ):
                converted[key] = value
            else:
                converted[key] = json.dumps(value, default=str, sort_keys=True)
        return converted

    def _finish_otel_span(
        self,
        span: OtelSpan | None,
        status: SpanStatus,
        attributes: dict[str, Any],
        error: BaseException | None = None,
    ) -> None:
        if span is None:
            return
        span.set_attributes(self._otel_attributes(attributes))
        span.set_attribute("app.span.status", status.value)
        if error is not None:
            span.set_attribute("error.type", type(error).__name__)
        if status is SpanStatus.ERROR:
            description = (
                type(error).__name__ if error is not None else "operation failed"
            )
            span.set_status(Status(StatusCode.ERROR, description))

    def _finish(
        self,
        *,
        name: str,
        context: TraceContext,
        span_id: str,
        status: SpanStatus,
        started_at: datetime,
        started_counter: float,
        attributes: dict[str, Any] | None,
        error: BaseException | None = None,
    ) -> None:
        span = SpanRecord(
            trace_id=context.trace_id,
            attempt_id=context.attempt_id,
            span_id=span_id,
            parent_span_id=context.parent_span_id,
            name=name,
            status=status,
            started_at=started_at,
            ended_at=datetime.now(UTC).replace(tzinfo=None),
            duration_ms=(time.perf_counter() - started_counter) * 1000,
            attributes=dict(attributes or {}),
            error_type=None if error is None else type(error).__name__,
            error_message=None if error is None else str(error),
        )
        try:
            self._repository.finish(span)
        except Exception:
            logger.exception(
                "Failed to persist observability span",
                extra={
                    "trace_id": span.trace_id,
                    "span_id": span.span_id,
                    "span_name": span.name,
                },
            )

    def _start(self, span: SpanRecord) -> None:
        try:
            self._repository.start(span)
        except Exception:
            logger.exception(
                "Failed to persist running observability span",
                extra={
                    "trace_id": span.trace_id,
                    "span_id": span.span_id,
                    "span_name": span.name,
                },
            )
