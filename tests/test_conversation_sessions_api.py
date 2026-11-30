from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    database_url = f"sqlite:///{tmp_path / 'sessions.db'}"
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


def test_create_and_get_session(client: TestClient) -> None:
    created = client.post("/sessions", json={"title": "订单任务排障"})

    assert created.status_code == 201
    conversation = created.json()
    assert conversation["actor_id"] == "alice"
    assert conversation["title"] == "订单任务排障"

    fetched = client.get(f"/sessions/{conversation['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == conversation


def test_session_is_private_to_its_owner(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()

    response = client.get(
        f"/sessions/{conversation['id']}",
        headers={"Authorization": "Bearer bob-token"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "SESSION_ACCESS_DENIED"


def test_session_list_is_private_paginated_and_recently_active_first(
    client: TestClient,
) -> None:
    first = client.post("/sessions", json={"title": "first"}).json()
    second = client.post("/sessions", json={"title": "second"}).json()
    bob = client.post(
        "/sessions",
        json={"title": "bob"},
        headers={"Authorization": "Bearer bob-token"},
    )
    original_first_updated_at = first["updated_at"]

    sent = client.post(
        f"/sessions/{first['id']}/messages",
        json={"content": "重新活跃", "idempotency_key": "message-1"},
    )
    page = client.get("/sessions", params={"limit": 1, "offset": 0})

    assert bob.status_code == 201
    assert sent.status_code == 201
    assert page.status_code == 200
    assert page.json()["total"] == 2
    assert page.json()["items"][0]["id"] == first["id"]
    assert page.json()["items"][0]["updated_at"] > original_first_updated_at
    assert all(item["actor_id"] == "alice" for item in page.json()["items"])

    second_page = client.get("/sessions", params={"limit": 1, "offset": 1})
    assert [item["id"] for item in second_page.json()["items"]] == [
        second["id"]
    ]


def test_idempotent_message_retry_does_not_change_session_activity(
    client: TestClient,
) -> None:
    conversation = client.post("/sessions", json={}).json()
    body = {"content": "同一条消息", "idempotency_key": "message-1"}
    client.post(f"/sessions/{conversation['id']}/messages", json=body)
    after_first = client.get(f"/sessions/{conversation['id']}").json()

    retry = client.post(
        f"/sessions/{conversation['id']}/messages",
        json=body,
    )
    after_retry = client.get(f"/sessions/{conversation['id']}").json()

    assert retry.status_code == 200
    assert after_retry["updated_at"] == after_first["updated_at"]


def test_message_creates_run_with_session_as_thread(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()

    response = client.post(
        f"/sessions/{conversation['id']}/messages",
        json={
            "content": "为什么 daily-revenue 失败？",
            "idempotency_key": "message-1",
        },
    )

    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "QUEUED"
    assert run["question"] == "为什么 daily-revenue 失败？"
    assert run["thread_id"] == conversation["id"]


def test_message_retry_reuses_run_within_session(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()
    body = {"content": "继续排查", "idempotency_key": "message-1"}

    first = client.post(
        f"/sessions/{conversation['id']}/messages",
        json=body,
    )
    second = client.post(
        f"/sessions/{conversation['id']}/messages",
        json=body,
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]

    history = client.get(f"/sessions/{conversation['id']}/messages")
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["content"] == "继续排查"
    assert history.json()["items"][0]["run_id"] == first.json()["id"]


def test_message_key_cannot_be_reused_with_different_content(
    client: TestClient,
) -> None:
    conversation = client.post("/sessions", json={}).json()
    url = f"/sessions/{conversation['id']}/messages"
    client.post(
        url,
        json={"content": "第一条内容", "idempotency_key": "message-1"},
    )

    response = client.post(
        url,
        json={"content": "被替换的内容", "idempotency_key": "message-1"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "MESSAGE_CONFLICT"


def test_message_history_supports_pagination(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()
    url = f"/sessions/{conversation['id']}/messages"
    for number in range(3):
        response = client.post(
            url,
            json={
                "content": f"问题 {number}",
                "idempotency_key": f"message-{number}",
            },
        )
        assert response.status_code == 201

    page = client.get(url, params={"limit": 2, "offset": 1})

    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["limit"] == 2
    assert page.json()["offset"] == 1
    assert [item["content"] for item in page.json()["items"]] == [
        "问题 1",
        "问题 2",
    ]


def test_timeline_aggregates_messages_and_run_state(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()
    message_response = client.post(
        f"/sessions/{conversation['id']}/messages",
        json={"content": "诊断任务", "idempotency_key": "message-1"},
    )
    run = message_response.json()

    response = client.get(f"/sessions/{conversation['id']}/timeline")

    assert response.status_code == 200
    timeline = response.json()
    assert timeline["total"] == 1
    assert timeline["items"] == [
        {
            "message_id": timeline["items"][0]["message_id"],
            "content": "诊断任务",
            "run_id": run["id"],
            "run_status": "QUEUED",
            "trace_id": run["trace_id"],
            "answer": None,
            "total_tokens": 0,
            "approval_request": None,
            "created_at": timeline["items"][0]["created_at"],
        }
    ]


def test_timeline_is_private_and_paginated(client: TestClient) -> None:
    conversation = client.post("/sessions", json={}).json()
    url = f"/sessions/{conversation['id']}/messages"
    for number in range(3):
        client.post(
            url,
            json={
                "content": f"问题 {number}",
                "idempotency_key": f"message-{number}",
            },
        )

    page = client.get(
        f"/sessions/{conversation['id']}/timeline",
        params={"limit": 1, "offset": 1},
    )
    forbidden = client.get(
        f"/sessions/{conversation['id']}/timeline",
        headers={"Authorization": "Bearer bob-token"},
    )

    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert [item["content"] for item in page.json()["items"]] == ["问题 1"]
    assert forbidden.status_code == 403


def test_same_message_key_in_different_sessions_creates_distinct_runs(
    client: TestClient,
) -> None:
    first_session = client.post("/sessions", json={}).json()
    second_session = client.post("/sessions", json={}).json()
    body = {"content": "排查任务", "idempotency_key": "message-1"}

    first = client.post(
        f"/sessions/{first_session['id']}/messages",
        json=body,
    )
    second = client.post(
        f"/sessions/{second_session['id']}/messages",
        json=body,
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]


def test_cannot_send_message_to_another_users_session(
    client: TestClient,
) -> None:
    conversation = client.post("/sessions", json={}).json()

    response = client.post(
        f"/sessions/{conversation['id']}/messages",
        json={"content": "越权消息", "idempotency_key": "message-1"},
        headers={"Authorization": "Bearer bob-token"},
    )

    assert response.status_code == 403
