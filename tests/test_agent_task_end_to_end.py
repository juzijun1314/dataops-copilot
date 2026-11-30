import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from celery import Celery
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.agents.factory import AgentRuntimeDependencies, make_agent_factory
from app.agents.tools import RegisteredTool, ToolRegistry
from app.clients.llm_client import LLMClient
from app.db.database import create_db_engine, create_session_factory
from app.main import create_app
from app.observability.repository import SqlAlchemySpanRepository
from app.observability.tracing import Tracer
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)
from app.tasks.composition import build_executor_factory
from app.tasks.outbox_task import register_task_outbox_dispatch_task
from app.tasks.worker import register_execute_task


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class NoArguments(BaseModel):
    pass


class RecordingSender:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def send_task(self, name, args, queue, headers) -> None:
        self.calls.append(
            {"name": name, "args": args, "queue": queue, "headers": headers}
        )


@pytest.fixture
def end_to_end_runtime(
    tmp_path: Path,
) -> Iterator[tuple[TestClient, Celery, object, RecordingSender]]:
    database_url = f"sqlite:///{tmp_path / 'agent-e2e.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")

    engine = create_db_engine(database_url)
    session_factory = create_session_factory(engine)
    tracer = Tracer(SqlAlchemySpanRepository(session_factory))

    def model_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["messages"][-1]["content"] == "Explain the task pipeline"
        return httpx.Response(
            200,
            json={
                "decision": {
                    "final_answer": "The task pipeline completed successfully."
                },
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 6,
                    "total_tokens": 16,
                },
            },
        )

    async def unused_tool(_arguments: BaseModel) -> dict[str, object]:
        return {"unused": True}

    agent_factory = make_agent_factory(
        AgentRuntimeDependencies(
            llm_client=LLMClient(
                base_url="https://llm.example.test",
                model="test-model",
                transport=httpx.MockTransport(model_handler),
                tracer=tracer,
            ),
            tool_provider=ToolRegistry(
                [
                    RegisteredTool(
                        name="unused_tool",
                        description="Unused test tool",
                        arguments_model=NoArguments,
                        handler=unused_tool,
                    )
                ]
            ),
            tracer=tracer,
        )
    )

    celery_app = Celery(
        "agent-e2e",
        broker="memory://",
        backend="cache+memory://",
    )
    celery_app.conf.task_always_eager = True
    register_execute_task(
        celery_app,
        build_executor_factory(
            session_factory,
            agent_factory,
            tracer=tracer,
        ),
    )
    sender = RecordingSender()
    dispatch_task = register_task_outbox_dispatch_task(
        celery_app,
        session_factory,
        sender=sender,
    )

    verifier = StaticAccessTokenVerifier(
        {"e2e-token": AuthenticatedActor(actor_id="e2e-user")}
    )
    with TestClient(
        create_app(
            database_url=database_url,
            token_verifier=verifier,
        )
    ) as client:
        client.headers["Authorization"] = "Bearer e2e-token"
        yield client, celery_app, dispatch_task, sender
    engine.dispose()


def test_http_outbox_celery_agent_result_and_trace_end_to_end(
    end_to_end_runtime: tuple[TestClient, Celery, object, RecordingSender],
) -> None:
    client, celery_app, dispatch_task, sender = end_to_end_runtime
    submitted = client.post(
        "/tasks/submit",
        json={
            "name": "agent.run",
            "payload": {"query": "Explain the task pipeline"},
        },
    )
    assert submitted.status_code == 201
    task = submitted.json()
    assert task["status"] == "QUEUED"

    dispatch_result = dispatch_task.apply().get()
    assert dispatch_result == {"published": 2, "failed": 0}
    execute_message = next(
        call
        for call in sender.calls
        if call["name"] == "app.tasks.worker.execute_task"
    )
    assert execute_message["queue"] == "task-execution"

    execution_result = celery_app.tasks[
        "app.tasks.worker.execute_task"
    ].apply(args=execute_message["args"]).get()
    assert execution_result["status"] == "SUCCESS"

    task_id = task["id"]
    result_response = client.get(f"/tasks/{task_id}/result")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["final_answer"] == "The task pipeline completed successfully."
    assert result["total_tokens"] == 16

    task_response = client.get(f"/tasks/{task_id}")
    assert task_response.json()["status"] == "SUCCESS"

    trace_response = client.get(f"/traces/{task['trace_id']}")
    assert trace_response.status_code == 200
    span_names = {span["name"] for span in trace_response.json()["spans"]}
    assert {
        "task.execute",
        "agent.run",
        "agent.model_step",
        "llm.request",
    }.issubset(span_names)
