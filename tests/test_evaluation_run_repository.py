from datetime import UTC, datetime
from uuid import uuid4

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base, TaskRecord
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.repository import (
    SqlAlchemyEvaluationDatasetRepository,
    SqlAlchemyEvaluationRunRepository,
)
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunConfig,
    EvaluationRunService,
    EvaluationRunStatus,
)
from app.tasks.models import TaskStatus


def test_sql_run_repository_persists_plan_before_task_ids_exist() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    dataset_service = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    )
    created = dataset_service.create_dataset(
        "DataOps diagnostics",
        [
            AgentEvaluationCase(case_id="case-1", question="question 1"),
            AgentEvaluationCase(case_id="case-2", question="question 2"),
        ],
    )
    repository = SqlAlchemyEvaluationRunRepository(session_factory)

    started = EvaluationRunService(repository).start(
        created.initial_version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )

    loaded = repository.get_run(started.run.id)
    assert loaded is not None
    assert loaded.run.status is EvaluationRunStatus.QUEUED
    assert [item.position for item in loaded.case_runs] == [0, 1]
    assert all(item.task_id is None for item in loaded.case_runs)
    pending = repository.list_pending_dispatches()
    assert len(pending) == 2
    assert [item.case_key for item in pending] == ["case-1", "case-2"]
    engine.dispose()


def test_sql_run_repository_atomically_links_dispatched_task() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    created = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    ).create_dataset(
        "DataOps diagnostics",
        [AgentEvaluationCase(case_id="case-1", question="question")],
    )
    repository = SqlAlchemyEvaluationRunRepository(session_factory)
    started = EvaluationRunService(repository).start(
        created.initial_version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )
    [dispatch] = repository.list_pending_dispatches()
    task_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory.begin() as session:
        session.add(
            TaskRecord(
                id=task_id,
                trace_id=uuid4().hex,
                name="evaluation.case",
                payload={},
                idempotency_key=f"evaluation:{started.run.id}:case-1",
                status=TaskStatus.QUEUED,
                version=2,
                created_at=now,
                updated_at=now,
            )
        )

    repository.mark_dispatched(
        dispatch.id,
        dispatch.case_run_id,
        task_id,
        now,
    )

    loaded = repository.get_run(started.run.id)
    assert loaded is not None
    assert loaded.run.status is EvaluationRunStatus.RUNNING
    assert loaded.case_runs[0].task_id == task_id
    assert loaded.case_runs[0].status is EvaluationCaseRunStatus.QUEUED
    assert repository.list_pending_dispatches() == []

    repository.update_status_projection(
        started.run.id,
        {loaded.case_runs[0].id: EvaluationCaseRunStatus.COMPLETED},
        EvaluationRunStatus.COMPLETED,
        now,
    )
    completed = repository.get_run(started.run.id)
    assert completed is not None
    assert completed.case_runs[0].status is EvaluationCaseRunStatus.COMPLETED
    assert completed.run.status is EvaluationRunStatus.COMPLETED
    assert completed.run.finished_at == now
    engine.dispose()
