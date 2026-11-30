from celery import Celery

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.tasks.worker_bootstrap import register_production_tasks


class FakeAgent:
    pass


def test_register_production_tasks_registers_execute_task() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    celery_app = Celery("bootstrap-test", broker="memory://")

    task = register_production_tasks(
        celery_app,
        session_factory,
        lambda _service: FakeAgent(),
    )

    assert task.name == "app.tasks.worker.execute_task"
    assert celery_app.tasks[task.name].name == task.name
    engine.dispose()
