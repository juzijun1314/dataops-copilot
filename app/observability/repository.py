from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.orm_models import TraceSpanRecord
from app.observability.models import SpanRecord, SpanStatus


class TraceNotFoundError(Exception):
    def __init__(self, trace_id: str) -> None:
        self.trace_id = trace_id
        super().__init__(f"Trace {trace_id} was not found")


class SqlAlchemySpanRepository:
    """Persist spans independently from task business transactions."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def start(self, span: SpanRecord) -> None:
        with self._session_factory.begin() as session:
            session.add(self._to_record(span))

    def finish(self, span: SpanRecord) -> None:
        with self._session_factory.begin() as session:
            record = session.get(TraceSpanRecord, span.span_id)
            if record is None:
                session.add(self._to_record(span))
                return
            record.trace_id = span.trace_id
            record.attempt_id = span.attempt_id
            record.parent_span_id = span.parent_span_id
            record.name = span.name
            record.status = span.status
            record.started_at = span.started_at
            record.ended_at = span.ended_at
            record.duration_ms = span.duration_ms
            record.attributes = span.attributes
            record.error_type = span.error_type
            record.error_message = span.error_message

    def list_by_trace(self, trace_id: str) -> list[SpanRecord]:
        with self._session_factory() as session:
            records = session.scalars(
                select(TraceSpanRecord)
                .where(TraceSpanRecord.trace_id == trace_id)
                .order_by(TraceSpanRecord.started_at, TraceSpanRecord.span_id)
            ).all()
            return [self._to_model(record) for record in records]

    def get_trace(self, trace_id: str) -> list[SpanRecord]:
        spans = self.list_by_trace(trace_id)
        if not spans:
            raise TraceNotFoundError(trace_id)
        return spans

    def abandon_running_for_attempt(
        self,
        attempt_id: UUID,
        ended_at: datetime,
    ) -> int:
        """Close spans left RUNNING after task recovery confirms lease loss."""
        with self._session_factory.begin() as session:
            records = session.scalars(
                select(TraceSpanRecord)
                .where(TraceSpanRecord.attempt_id == attempt_id)
                .where(TraceSpanRecord.status == SpanStatus.RUNNING)
            ).all()
            for record in records:
                record.status = SpanStatus.ERROR
                record.ended_at = ended_at
                record.duration_ms = max(
                    0.0,
                    (ended_at - record.started_at).total_seconds() * 1000,
                )
                record.attributes = {
                    **record.attributes,
                    "recovery.reason": "attempt_heartbeat_expired",
                }
                record.error_type = "WorkerLostError"
                record.error_message = "task attempt heartbeat expired"
            return len(records)

    @staticmethod
    def _to_record(span: SpanRecord) -> TraceSpanRecord:
        return TraceSpanRecord(
            span_id=span.span_id,
            trace_id=span.trace_id,
            attempt_id=span.attempt_id,
            parent_span_id=span.parent_span_id,
            name=span.name,
            status=span.status,
            started_at=span.started_at,
            ended_at=span.ended_at,
            duration_ms=span.duration_ms,
            attributes=span.attributes,
            error_type=span.error_type,
            error_message=span.error_message,
        )

    @staticmethod
    def _to_model(record: TraceSpanRecord) -> SpanRecord:
        return SpanRecord(
            span_id=record.span_id,
            trace_id=record.trace_id,
            attempt_id=record.attempt_id,
            parent_span_id=record.parent_span_id,
            name=record.name,
            status=record.status,
            started_at=record.started_at,
            ended_at=record.ended_at,
            duration_ms=record.duration_ms,
            attributes=record.attributes,
            error_type=record.error_type,
            error_message=record.error_message,
        )
