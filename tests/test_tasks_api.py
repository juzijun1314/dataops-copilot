from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def upgrade_database(database_url: str) -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    database_url = f"sqlite:///{tmp_path / 'test_tasks.db'}"
    upgrade_database(database_url)

    verifier = StaticAccessTokenVerifier(
        {"valid-test-token": AuthenticatedActor(actor_id="test-user")}
    )
    with TestClient(
        create_app(database_url=database_url, token_verifier=verifier)
    ) as test_client:
        test_client.headers["Authorization"] = "Bearer valid-test-token"
        yield test_client


def create_task(client: TestClient) -> dict[str, object]:
    response = client.post(
        "/tasks",
        json={"name": "diagnose-order-delay", "payload": {"date": "2026-09-22"}},
    )
    assert response.status_code == 201
    return response.json()


def create_named_task(client: TestClient, name: str) -> dict[str, object]:
    response = client.post("/tasks", json={"name": name})
    assert response.status_code == 201
    return response.json()


def test_create_task_starts_in_created_status(client: TestClient) -> None:
    response = client.post(
        "/tasks",
        json={"name": "diagnose-order-delay", "payload": {"date": "2026-09-22"}},
    )
    task = response.json()

    assert response.headers["X-Request-ID"]
    assert task["status"] == "CREATED"
    assert task["version"] == 1
    assert len(str(task["trace_id"])) == 32
    assert task["idempotency_key"] is None
    assert datetime.fromisoformat(str(task["created_at"]))
    assert task["updated_at"] == task["created_at"]


def test_each_http_request_gets_a_distinct_request_id(client: TestClient) -> None:
    first = client.get("/tasks")
    second = client.get("/tasks")

    assert len(first.headers["X-Request-ID"]) == 32
    assert len(second.headers["X-Request-ID"]) == 32
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


def test_submit_task_starts_in_queued_status(client: TestClient) -> None:
    response = client.post(
        "/tasks/submit",
        json={"name": "queued-agent", "payload": {"query": "hello"}},
    )

    assert response.status_code == 201
    task = response.json()
    assert task["status"] == "QUEUED"
    assert task["actor_id"] == "test-user"
    assert task["version"] == 2
    events = client.get(f"/tasks/{task['id']}/events")
    assert [event["to_status"] for event in events.json()] == [
        "CREATED",
        "QUEUED",
    ]


def test_create_task_with_same_idempotency_key_returns_existing_task(
    client: TestClient,
) -> None:
    first_response = client.post(
        "/tasks",
        json={"name": "first-create", "idempotency_key": "create-task-1"},
    )
    second_response = client.post(
        "/tasks",
        json={"name": "second-create", "idempotency_key": "create-task-1"},
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 200
    assert second_response.json()["id"] == first_response.json()["id"]
    assert second_response.json()["name"] == "first-create"
    assert second_response.json()["idempotency_key"] == "create-task-1"
    assert second_response.json()["trace_id"] == first_response.json()["trace_id"]

    events_response = client.get(f"/tasks/{first_response.json()['id']}/events")

    assert events_response.status_code == 200
    assert len(events_response.json()) == 1


def test_create_task_without_idempotency_key_creates_new_tasks(
    client: TestClient,
) -> None:
    first_response = client.post("/tasks", json={"name": "first-create"})
    second_response = client.post("/tasks", json={"name": "second-create"})

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] != first_response.json()["id"]


def test_create_task_rejects_empty_name(client: TestClient) -> None:
    response = client.post("/tasks", json={"name": ""})

    assert response.status_code == 422


def test_list_tasks_returns_created_tasks(client: TestClient) -> None:
    first_task = create_named_task(client, "first-task")
    second_task = create_named_task(client, "second-task")

    response = client.get("/tasks")

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert response.json()["limit"] == 20
    assert response.json()["offset"] == 0
    assert [task["id"] for task in response.json()["items"]] == [
        first_task["id"],
        second_task["id"],
    ]


def test_list_tasks_can_filter_by_status(client: TestClient) -> None:
    queued_task = create_named_task(client, "queued-task")
    created_task = create_named_task(client, "created-task")
    client.post(
        f"/tasks/{queued_task['id']}/transitions",
        json={"target_status": "QUEUED", "expected_version": 1},
    )

    response = client.get("/tasks", params={"status": "CREATED"})

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [task["id"] for task in response.json()["items"]] == [created_task["id"]]


def test_list_tasks_supports_limit_and_offset(client: TestClient) -> None:
    create_named_task(client, "first-task")
    second_task = create_named_task(client, "second-task")
    third_task = create_named_task(client, "third-task")

    response = client.get("/tasks", params={"limit": 2, "offset": 1})

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert response.json()["limit"] == 2
    assert response.json()["offset"] == 1
    assert [task["id"] for task in response.json()["items"]] == [
        second_task["id"],
        third_task["id"],
    ]


def test_list_tasks_rejects_invalid_pagination(client: TestClient) -> None:
    response = client.get("/tasks", params={"limit": 0})

    assert response.status_code == 422


def test_valid_transition_updates_status_and_version(client: TestClient) -> None:
    task = create_task(client)

    response = client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "QUEUED", "expected_version": 1},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "QUEUED"
    assert response.json()["version"] == 2
    assert response.json()["created_at"] == task["created_at"]
    assert datetime.fromisoformat(str(response.json()["updated_at"])) >= (
        datetime.fromisoformat(str(task["updated_at"]))
    )


def test_list_task_events_returns_creation_and_transition_events(
    client: TestClient,
) -> None:
    task = create_task(client)
    client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "QUEUED", "expected_version": 1},
    )

    response = client.get(f"/tasks/{task['id']}/events")

    assert response.status_code == 200
    assert [
        {
            "from_status": event["from_status"],
            "to_status": event["to_status"],
            "version": event["version"],
        }
        for event in response.json()
    ] == [
        {"from_status": None, "to_status": "CREATED", "version": 1},
        {"from_status": "CREATED", "to_status": "QUEUED", "version": 2},
    ]


def test_list_task_events_returns_not_found_for_unknown_task(
    client: TestClient,
) -> None:
    response = client.get("/tasks/00000000-0000-0000-0000-000000000000/events")

    assert response.status_code == 404
    assert response.json()["code"] == "TASK_NOT_FOUND"


def test_invalid_transition_returns_domain_error(client: TestClient) -> None:
    task = create_task(client)

    response = client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "SUCCESS", "expected_version": 1},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "INVALID_TASK_TRANSITION"


def test_transition_rejects_stale_version(client: TestClient) -> None:
    task = create_task(client)
    client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "QUEUED", "expected_version": 1},
    )

    response = client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "RUNNING", "expected_version": 1},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "TASK_VERSION_CONFLICT"


def test_cancel_task_marks_task_as_cancelled(client: TestClient) -> None:
    task = create_task(client)

    response = client.post(f"/tasks/{task['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    assert response.json()["version"] == 2


def test_cancel_task_is_idempotent(client: TestClient) -> None:
    task = create_task(client)
    first_response = client.post(f"/tasks/{task['id']}/cancel")

    second_response = client.post(f"/tasks/{task['id']}/cancel")

    assert second_response.status_code == 200
    assert second_response.json()["status"] == "CANCELLED"
    assert second_response.json()["version"] == first_response.json()["version"]


def test_cancel_completed_task_returns_domain_error(client: TestClient) -> None:
    task = create_task(client)
    queued_response = client.post(
        f"/tasks/{task['id']}/transitions",
        json={"target_status": "QUEUED", "expected_version": 1},
    )
    running_response = client.post(
        f"/tasks/{task['id']}/transitions",
        json={
            "target_status": "RUNNING",
            "expected_version": queued_response.json()["version"],
        },
    )
    client.post(
        f"/tasks/{task['id']}/transitions",
        json={
            "target_status": "SUCCESS",
            "expected_version": running_response.json()["version"],
        },
    )

    response = client.post(f"/tasks/{task['id']}/cancel")

    assert response.status_code == 409
    assert response.json()["code"] == "INVALID_TASK_TRANSITION"


def test_unknown_task_returns_not_found(client: TestClient) -> None:
    response = client.get("/tasks/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404
    assert response.json()["code"] == "TASK_NOT_FOUND"


def test_task_result_is_not_available_until_worker_saves_it(client: TestClient) -> None:
    task = create_task(client)

    response = client.get(f"/tasks/{task['id']}/result")

    assert response.status_code == 200
    assert response.json() is None


def test_task_survives_app_restart(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'tasks.db'}"
    upgrade_database(database_url)

    with TestClient(create_app(database_url=database_url)) as first_client:
        task = create_task(first_client)

    with TestClient(create_app(database_url=database_url)) as restarted_client:
        response = restarted_client.get(f"/tasks/{task['id']}")

    assert response.status_code == 200
    assert response.json() == task
