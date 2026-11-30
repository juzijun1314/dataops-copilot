from celery import Celery
from sqlalchemy import select

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base, TaskRecord
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.dispatch_task import register_evaluation_dispatch_task
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.reconcile_task import (
    RECONCILE_TASK_NAME,
    register_evaluation_reconcile_task,
)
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


def test_periodic_reconciler_converges_run_and_stops_scanning_terminal_run() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    created = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    ).create_dataset(
        "reconcile dataset",
        [
            AgentEvaluationCase(case_id="case-1", question="question 1"),
            AgentEvaluationCase(case_id="case-2", question="question 2"),
        ],
    )
    run_repository = SqlAlchemyEvaluationRunRepository(session_factory)
    started = EvaluationRunService(run_repository).start(
        created.initial_version,
        EvaluationRunConfig(
            model_version="model-a",
            prompt_version="prompt-v1",
            agent_version="agent-v1",
            judge_version="judge-v1",
        ),
    )
    celery_app = Celery(
        "evaluation-reconcile-test",
        broker="memory://",
        backend="cache+memory://",
    )
    celery_app.conf.task_always_eager = True
    register_evaluation_dispatch_task(celery_app, session_factory).apply().get()
    reconcile_task = register_evaluation_reconcile_task(
        celery_app,
        session_factory,
        interval_seconds=4.0,
    )

    queued = reconcile_task.apply().get()
    queued_run = run_repository.get_run(started.run.id)

    assert queued == {"scanned": 1, "reconciled": 1, "failed": 0}
    assert queued_run is not None
    assert queued_run.run.status is EvaluationRunStatus.QUEUED
    assert all(
        item.status is EvaluationCaseRunStatus.QUEUED
        for item in queued_run.case_runs
    )

    with session_factory.begin() as session:
        records = session.scalars(select(TaskRecord)).all()
        for record in records:
            record.status = TaskStatus.SUCCESS

    completed = reconcile_task.apply().get()
    completed_run = run_repository.get_run(started.run.id)

    assert completed == {"scanned": 1, "reconciled": 1, "failed": 0}
    assert completed_run is not None
    assert completed_run.run.status is EvaluationRunStatus.COMPLETED
    assert completed_run.run.finished_at is not None
    assert all(
        item.status is EvaluationCaseRunStatus.COMPLETED
        for item in completed_run.case_runs
    )
    assert reconcile_task.apply().get() == {
        "scanned": 0,
        "reconciled": 0,
        "failed": 0,
    }
    assert celery_app.tasks[RECONCILE_TASK_NAME].name == reconcile_task.name
    assert celery_app.conf.beat_schedule[
        "reconcile-active-evaluation-runs"
    ] == {"task": RECONCILE_TASK_NAME, "schedule": 4.0}
    engine.dispose()
