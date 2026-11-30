from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.core.settings import Settings
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    database_url = f"sqlite:///{tmp_path / 'runs.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    verifier = StaticAccessTokenVerifier(
        {
            "alice-token": AuthenticatedActor(actor_id="alice"),
            "bob-token": AuthenticatedActor(actor_id="bob"),
        }
    )
    with TestClient(
        create_app(database_url=database_url, token_verifier=verifier)
    ) as test_client:
        test_client.headers["Authorization"] = "Bearer alice-token"
        yield test_client


def test_create_run_exposes_product_model_and_queues_agent_task(
    client: TestClient,
) -> None:
    response = client.post(
        "/runs",
        json={
            "question": "为什么 daily-revenue 失败了？",
            "thread_id": "conversation-1",
            "idempotency_key": "run-request-1",
        },
    )

    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "QUEUED"
    assert run["question"] == "为什么 daily-revenue 失败了？"
    assert run["thread_id"] == "conversation-1"
    assert run["answer"] is None
    assert run["total_tokens"] == 0
    assert "payload" not in run
    assert "version" not in run

    task = client.get(f"/tasks/{run['id']}").json()
    assert task["name"] == "agent.run"
    assert task["payload"] == {
        "query": "为什么 daily-revenue 失败了？",
        "thread_id": "conversation-1",
    }
    assert task["actor_id"] == "alice"


def test_create_run_is_idempotent(client: TestClient) -> None:
    body = {"question": "诊断任务", "idempotency_key": "same-run"}

    first = client.post("/runs", json=body)
    second = client.post("/runs", json=body)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]


def test_active_run_capacity_is_actor_scoped_and_idempotent(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'capacity.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    verifier = StaticAccessTokenVerifier(
        {
            "alice-token": AuthenticatedActor(actor_id="alice"),
            "bob-token": AuthenticatedActor(actor_id="bob"),
        }
    )

    with TestClient(
        create_app(
            database_url=database_url,
            settings=Settings(max_active_agent_runs_per_actor=1),
            token_verifier=verifier,
        )
    ) as limited_client:
        limited_client.headers["Authorization"] = "Bearer alice-token"
        first_body = {"question": "first", "idempotency_key": "first"}
        first = limited_client.post("/runs", json=first_body)
        rejected = limited_client.post(
            "/runs",
            json={"question": "second", "idempotency_key": "second"},
        )
        retry = limited_client.post("/runs", json=first_body)
        bob = limited_client.post(
            "/runs",
            json={"question": "bob run", "idempotency_key": "bob"},
            headers={"Authorization": "Bearer bob-token"},
        )

        assert first.status_code == 201
        assert rejected.status_code == 429
        assert rejected.headers["Retry-After"] == "2"
        assert rejected.json()["code"] == "AGENT_RUN_CAPACITY_EXCEEDED"
        assert retry.status_code == 200
        assert retry.json()["id"] == first.json()["id"]
        assert bob.status_code == 201

        cancelled = limited_client.post(f"/runs/{first.json()['id']}/cancel")
        admitted_after_cancel = limited_client.post(
            "/runs",
            json={"question": "third", "idempotency_key": "third"},
        )

        assert cancelled.status_code == 200
        assert admitted_after_cancel.status_code == 201


def test_run_idempotency_is_scoped_to_the_authenticated_actor(
    client: TestClient,
) -> None:
    body = {"question": "诊断任务", "idempotency_key": "same-client-key"}

    alice = client.post("/runs", json=body)
    bob = client.post(
        "/runs",
        json=body,
        headers={"Authorization": "Bearer bob-token"},
    )

    assert alice.status_code == 201
    assert bob.status_code == 201
    assert bob.json()["id"] != alice.json()["id"]


def test_run_is_only_visible_to_its_owner(client: TestClient) -> None:
    created = client.post("/runs", json={"question": "诊断任务"}).json()

    response = client.get(
        f"/runs/{created['id']}",
        headers={"Authorization": "Bearer bob-token"},
    )

    assert response.status_code == 403


def test_cancel_run_uses_existing_task_state_machine(client: TestClient) -> None:
    created = client.post("/runs", json={"question": "诊断任务"}).json()

    response = client.post(f"/runs/{created['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"


def test_create_run_requires_a_non_empty_question(client: TestClient) -> None:
    response = client.post("/runs", json={"question": ""})

    assert response.status_code == 422


def move_run_to_waiting_approval(client: TestClient, run_id: str) -> None:
    running = client.post(
        f"/tasks/{run_id}/transitions",
        json={"target_status": "RUNNING", "expected_version": 2},
    )
    assert running.status_code == 200
    waiting = client.post(
        f"/tasks/{run_id}/transitions",
        json={"target_status": "WAITING_APPROVAL", "expected_version": 3},
    )
    assert waiting.status_code == 200


def test_product_approval_requeues_run_and_is_idempotent(
    client: TestClient,
) -> None:
    run = client.post("/runs", json={"question": "请重跑任务"}).json()
    move_run_to_waiting_approval(client, run["id"])
    body = {"approved": True, "reason": "确认重跑"}

    first = client.post(f"/runs/{run['id']}/approve", json=body)
    second = client.post(f"/runs/{run['id']}/approve", json=body)

    assert first.status_code == 200
    assert first.json()["status"] == "QUEUED"
    assert first.json()["approval_request"] is None
    assert second.status_code == 200
    assert second.json()["status"] == "QUEUED"


def test_product_rejection_cancels_run_and_conflicting_retry_fails(
    client: TestClient,
) -> None:
    run = client.post("/runs", json={"question": "请重跑任务"}).json()
    move_run_to_waiting_approval(client, run["id"])

    rejected = client.post(
        f"/runs/{run['id']}/approve",
        json={"approved": False, "reason": "风险过高"},
    )
    conflicting = client.post(
        f"/runs/{run['id']}/approve",
        json={"approved": True, "reason": "改为批准"},
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "CANCELLED"
    assert conflicting.status_code == 409
    assert conflicting.json()["code"] == "RUN_APPROVAL_CONFLICT"


def test_product_approval_requires_run_owner(client: TestClient) -> None:
    run = client.post("/runs", json={"question": "请重跑任务"}).json()
    move_run_to_waiting_approval(client, run["id"])

    response = client.post(
        f"/runs/{run['id']}/approve",
        json={"approved": True},
        headers={"Authorization": "Bearer bob-token"},
    )

    assert response.status_code == 403


def test_run_list_is_private_filters_product_runs_and_supports_status(
    client: TestClient,
) -> None:
    first = client.post("/runs", json={"question": "first"}).json()
    second = client.post("/runs", json={"question": "second"}).json()
    client.post(f"/runs/{first['id']}/cancel")
    client.post(
        "/runs",
        json={"question": "bob"},
        headers={"Authorization": "Bearer bob-token"},
    )
    client.post("/tasks", json={"name": "not-an-agent-run"})

    all_runs = client.get("/runs")
    queued = client.get("/runs", params={"status": "QUEUED"})

    assert all_runs.status_code == 200
    assert all_runs.json()["total"] == 2
    assert [item["id"] for item in all_runs.json()["items"]] == [
        second["id"],
        first["id"],
    ]
    assert all(item["question"] != "bob" for item in all_runs.json()["items"])
    assert queued.status_code == 200
    assert queued.json()["total"] == 1
    assert queued.json()["items"][0]["id"] == second["id"]


def test_run_list_supports_pagination(client: TestClient) -> None:
    created = [
        client.post("/runs", json={"question": f"run-{number}"}).json()
        for number in range(3)
    ]

    response = client.get("/runs", params={"limit": 1, "offset": 1})

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert response.json()["limit"] == 1
    assert response.json()["offset"] == 1
    assert response.json()["items"][0]["id"] == created[1]["id"]
