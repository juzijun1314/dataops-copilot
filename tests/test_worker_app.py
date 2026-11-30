from celery import Celery

from app.agents.tools import ToolRegistry
from app.core.settings import Settings
from app.observability.repository import SqlAlchemySpanRepository
from app.tasks.worker_app import build_worker_runtime, configure_worker_app


def test_configure_worker_app_builds_database_backed_task_registration(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'worker.db'}"
    settings = Settings(database_url=database_url)
    app = Celery("worker-app-test", broker="memory://")

    configured = configure_worker_app(
        settings,
        lambda _service: object(),
        app,
    )

    assert configured is app
    assert configured.tasks["app.tasks.worker.execute_task"].name == (
        "app.tasks.worker.execute_task"
    )


def test_build_worker_runtime_shares_sql_tracer_across_dependencies(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'traced-worker.db'}"
    settings = Settings(database_url=database_url)
    app = Celery("traced-worker-app-test", broker="memory://")

    captured_dependencies = {}
    tool_provider = ToolRegistry([])

    def tool_provider_factory(session_factory, tracer):
        captured_dependencies["session_factory"] = session_factory
        captured_dependencies["tracer"] = tracer
        return tool_provider

    runtime = build_worker_runtime(
        settings,
        tool_provider_factory,
        app,
    )

    assert runtime.app is app
    assert runtime.app.tasks["app.tasks.worker.execute_task"].name == (
        "app.tasks.worker.execute_task"
    )
    assert isinstance(runtime.tracer._repository, SqlAlchemySpanRepository)
    assert runtime.tracer._otel_tracer is not None
    assert runtime.celery_instrumentor.is_instrumented_by_opentelemetry
    assert runtime.tracer._repository._session_factory is runtime.session_factory
    assert captured_dependencies == {
        "session_factory": runtime.session_factory,
        "tracer": runtime.tracer,
    }
    agent = runtime.agent_factory(object())
    assert agent._tracer is runtime.tracer
    assert agent._llm_client._tracer is runtime.tracer
    assert agent._tool_provider is tool_provider
    assert runtime.case_evaluator_factory() is not None
    runtime.close()
