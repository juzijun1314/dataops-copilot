

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.tasks.composition import build_executor_factory
from app.tasks.execution import TaskCommandExecutor
from app.tasks.handler_registry import TaskHandlerRegistry
from app.tasks.service import TaskService


class FakeAgent:
    pass


def test_executor_factory_creates_session_scoped_executor() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    seen = []

    def agent_factory(service: TaskService) -> FakeAgent:
        seen.append(service)
        return FakeAgent()

    executor_factory = build_executor_factory(factory, agent_factory)

    with executor_factory() as executor:
        assert isinstance(executor, TaskCommandExecutor)
        assert len(seen) == 1

    engine.dispose()


def test_executor_factory_registers_evaluation_case_override() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    executor_factory = build_executor_factory(
        factory,
        lambda _service: FakeAgent(),
        case_evaluator_factory=lambda: object(),
    )

    with executor_factory() as executor:
        assert isinstance(executor._handler, TaskHandlerRegistry)
        assert "evaluation.case" in executor._handler._handlers
        assert executor._handler._default_handler is not None

    engine.dispose()
