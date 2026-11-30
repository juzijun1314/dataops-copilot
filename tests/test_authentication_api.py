from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def migrated_database(tmp_path: Path) -> str:
    database_url = f"sqlite:///{tmp_path / 'auth.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def test_submit_requires_valid_bearer_token_and_persists_actor(
    tmp_path: Path,
) -> None:
    verifier = StaticAccessTokenVerifier(
        {
            "token-a": AuthenticatedActor(actor_id="user-a"),
            "token-b": AuthenticatedActor(actor_id="user-b"),
        }
    )
    with TestClient(
        create_app(
            database_url=migrated_database(tmp_path),
            token_verifier=verifier,
        )
    ) as client:
        missing = client.post(
            "/tasks/submit",
            json={"name": "agent-run", "payload": {"query": "q"}},
        )
        invalid = client.post(
            "/tasks/submit",
            headers={"Authorization": "Bearer forged-token"},
            json={"name": "agent-run", "payload": {"query": "q"}},
        )
        valid = client.post(
            "/tasks/submit",
            headers={"Authorization": "Bearer token-a"},
            json={
                "name": "agent-run",
                "payload": {"query": "q", "user_id": "forged-admin"},
            },
        )
        forbidden = client.post(
            f"/tasks/{valid.json()['id']}/approve",
            headers={"Authorization": "Bearer token-b"},
            json={"approved": True},
        )

    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert invalid.status_code == 401
    assert valid.status_code == 201
    assert valid.json()["actor_id"] == "user-a"
    assert valid.json()["payload"]["user_id"] == "forged-admin"
    assert forbidden.status_code == 403


def test_submit_fails_closed_without_token_verifier(tmp_path: Path) -> None:
    with TestClient(
        create_app(database_url=migrated_database(tmp_path))
    ) as client:
        response = client.post(
            "/tasks/submit",
            headers={"Authorization": "Bearer any-token"},
            json={"name": "agent-run", "payload": {"query": "q"}},
        )

    assert response.status_code == 503
