from celery import Celery

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.dispatch_task import (
    DISPATCH_TASK_NAME,
    register_evaluation_dispatch_task,
)
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.repository import (
    SqlAlchemyEvaluationDatasetRepository,
    SqlAlchemyEvaluationRunRepository,
)
from app.evaluation.runs import EvaluationRunConfig, EvaluationRunService
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService


def test_periodic_dispatch_task_publishes_each_case_idempotently() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    created = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    ).create_dataset(
        "dispatch dataset",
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
        "evaluation-dispatch-test",
        broker="memory://",
        backend="cache+memory://",
    )
    celery_app.conf.task_always_eager = True
    dispatch_task = register_evaluation_dispatch_task(
        celery_app,
        session_factory,
        interval_seconds=3.0,
    )

    first = dispatch_task.apply().get()
    second = dispatch_task.apply().get()

    assert first == {"published": 2, "failed": 0}
    assert second == {"published": 0, "failed": 0}
    assert celery_app.tasks[DISPATCH_TASK_NAME].name == dispatch_task.name
    assert celery_app.conf.beat_schedule[
        "dispatch-pending-evaluation-cases"
    ] == {"task": DISPATCH_TASK_NAME, "schedule": 3.0}
    with session_factory() as session:
        assert TaskService(SqlAlchemyTaskRepository(session)).list(limit=10).total == 2
    loaded = run_repository.get_run(started.run.id)
    assert loaded is not None
    assert all(case_run.task_id is not None for case_run in loaded.case_runs)
    assert run_repository.list_pending_dispatches() == []
    engine.dispose()
