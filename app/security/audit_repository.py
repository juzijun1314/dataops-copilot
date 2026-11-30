from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.orm_models import ToolAuditRecordRow
from app.security.audit import (
    ToolAuditConflictError,
    ToolAuditRecord,
    ToolAuditStatus,
    _validate_same_operation,
)


class SqlAlchemyToolAuditRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def start(self, record: ToolAuditRecord) -> ToolAuditRecord:
        with self._session_factory.begin() as session:
            existing = session.scalar(
                select(ToolAuditRecordRow).where(
                    ToolAuditRecordRow.operation_id == record.operation_id
                )
            )
            if existing is not None:
                model = self._to_model(existing)
                _validate_same_operation(model, record)
                return model
            session.add(self._to_row(record))
        return record.model_copy(deep=True)

    def finish(
        self,
        operation_id: str,
        status: ToolAuditStatus,
        *,
        error_type: str | None = None,
    ) -> ToolAuditRecord:
        if status is ToolAuditStatus.STARTED:
            raise ValueError("finish requires a terminal audit status")
        with self._session_factory.begin() as session:
            row = session.scalar(
                select(ToolAuditRecordRow).where(
                    ToolAuditRecordRow.operation_id == operation_id
                )
            )
            if row is None:
                raise KeyError(operation_id)
            if row.status is not ToolAuditStatus.STARTED:
                if row.status is not status or row.error_type != error_type:
                    raise ToolAuditConflictError(operation_id)
                return self._to_model(row)
            row.status = status
            row.finished_at = datetime.now(UTC).replace(tzinfo=None)
            row.error_type = error_type
            session.flush()
            return self._to_model(row)

    def get(self, operation_id: str) -> ToolAuditRecord | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(ToolAuditRecordRow).where(
                    ToolAuditRecordRow.operation_id == operation_id
                )
            )
            return None if row is None else self._to_model(row)

    @staticmethod
    def _to_row(record: ToolAuditRecord) -> ToolAuditRecordRow:
        return ToolAuditRecordRow(
            id=record.id,
            operation_id=record.operation_id,
            actor_id=record.actor_id,
            action=record.action,
            resource_type=record.resource_type,
            resource_id=record.resource_id,
            status=record.status,
            trace_id=record.trace_id,
            started_at=record.started_at,
            finished_at=record.finished_at,
            error_type=record.error_type,
        )

    @staticmethod
    def _to_model(row: ToolAuditRecordRow) -> ToolAuditRecord:
        return ToolAuditRecord(
            id=row.id,
            operation_id=row.operation_id,
            actor_id=row.actor_id,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            status=row.status,
            trace_id=row.trace_id,
            started_at=row.started_at,
            finished_at=row.finished_at,
            error_type=row.error_type,
        )


__all__ = ["SqlAlchemyToolAuditRepository"]
