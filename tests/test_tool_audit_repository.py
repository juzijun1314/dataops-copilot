from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.security.audit import ToolAuditRecord, ToolAuditStatus
from app.security.audit_repository import SqlAlchemyToolAuditRepository


def test_sql_audit_repository_persists_idempotent_lifecycle() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    repository = SqlAlchemyToolAuditRepository(
        create_session_factory(engine)
    )
    started = ToolAuditRecord(
        operation_id="operation-1",
        actor_id="operator-1",
        action="retry_task",
        resource_type="data_task",
        resource_id="daily-revenue",
        trace_id="trace-1",
    )

    first = repository.start(started)
    duplicate = repository.start(started)
    finished = repository.finish(
        "operation-1",
        ToolAuditStatus.SUCCEEDED,
    )
    duplicate_finish = repository.finish(
        "operation-1",
        ToolAuditStatus.SUCCEEDED,
    )

    assert first == duplicate
    assert finished == duplicate_finish
    assert finished.status is ToolAuditStatus.SUCCEEDED
    assert finished.finished_at is not None
    assert repository.get("operation-1") == finished
    engine.dispose()
