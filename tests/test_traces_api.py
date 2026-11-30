from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import TaskAttemptRecord, TaskRecord
from app.main import create_app
from app.observability.models import SpanRecord, SpanStatus
from app.observability.repository import SqlAlchemySpanRepository
from app.tasks.models import TaskAttemptStatus, TaskStatus


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def upgrade_database(database_url: str) -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")


def seed_trace(database_url: str, trace_id: str) -> None:
    engine = create_db_engine(database_url)
    session_factory = create_session_factory(engine)
    task_id = uuid4()
    attempt_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory.begin() as session:
        session.add(
            TaskRecord(
                id=task_id,
                trace_id=trace_id,
                name="trace-api-task",
                payload={},
                idempotency_key=None,
                status=TaskStatus.RUNNING,
                version=3,
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            TaskAttemptRecord(
                id=attempt_id,
                task_id=task_id,
                attempt_number=1,
                status=TaskAttemptStatus.RUNNING,
                lease_token=uuid4(),
                started_at=now,
                heartbeat_at=now,
            )
        )
    repository = SqlAlchemySpanRepository(session_factory)
    repository.start(
        SpanRecord(
            span_id="span-root",
            trace_id=trace_id,
            attempt_id=attempt_id,
            name="task.execute",
            status=SpanStatus.RUNNING,
            started_at=now,
            attributes={"task.name": "trace-api-task"},
        )
    )
    engine.dispose()


def test_get_trace_returns_persisted_spans(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'trace-api.db'}"
    upgrade_database(database_url)
    seed_trace(database_url, "trace-api-123")

    with TestClient(create_app(database_url=database_url)) as client:
        response = client.get("/traces/trace-api-123")

    assert response.status_code == 200
    body = response.json()
    assert body["trace_id"] == "trace-api-123"
    assert len(body["spans"]) == 1
    assert body["spans"][0]["span_id"] == "span-root"
    assert body["spans"][0]["status"] == "RUNNING"
    assert body["spans"][0]["ended_at"] is None


def test_get_trace_returns_404_for_unknown_trace(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'missing-trace.db'}"
    upgrade_database(database_url)

    with TestClient(create_app(database_url=database_url)) as client:
        response = client.get("/traces/missing-trace")

    assert response.status_code == 404
    assert response.json()["code"] == "TRACE_NOT_FOUND"


def test_get_trace_tree_returns_nested_projection(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'trace-tree-api.db'}"
    upgrade_database(database_url)
    trace_id = "trace-tree-123"
    seed_trace(database_url, trace_id)

    engine = create_db_engine(database_url)
    session_factory = create_session_factory(engine)
    root = SqlAlchemySpanRepository(session_factory).get_trace(trace_id)[0]
    child = SpanRecord(
        span_id="span-child",
        trace_id=trace_id,
        attempt_id=root.attempt_id,
        parent_span_id=root.span_id,
        name="agent.run",
        status=SpanStatus.RUNNING,
        started_at=root.started_at,
    )
    SqlAlchemySpanRepository(session_factory).start(child)
    engine.dispose()

    with TestClient(create_app(database_url=database_url)) as client:
        response = client.get(f"/traces/{trace_id}/tree")

    assert response.status_code == 200
    body = response.json()
    assert body["roots"][0]["span"]["span_id"] == "span-root"
    assert body["roots"][0]["children"][0]["span"]["span_id"] == "span-child"
