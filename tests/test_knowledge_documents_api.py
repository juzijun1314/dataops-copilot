from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.orm_models import KnowledgeChunkRecord
from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DeterministicEmbeddingProvider:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [
            [float(len(text)), 1.0, float(index + 1)]
            for index, text in enumerate(texts)
        ]


@pytest.fixture
def knowledge_client(
    tmp_path: Path,
) -> Iterator[tuple[TestClient, str, DeterministicEmbeddingProvider]]:
    database_url = f"sqlite:///{tmp_path / 'knowledge.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    verifier = StaticAccessTokenVerifier(
        {"token": AuthenticatedActor(actor_id="knowledge-editor")}
    )
    provider = DeterministicEmbeddingProvider()
    with TestClient(
        create_app(
            database_url=database_url,
            token_verifier=verifier,
            embedding_provider=provider,
            embedding_model_name="embedding-test-v1",
        )
    ) as client:
        client.headers["Authorization"] = "Bearer token"
        yield client, database_url, provider


def test_import_and_list_knowledge_document(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, _, _ = knowledge_client
    content = "A" * 600

    imported = client.post(
        "/knowledge/documents",
        json={
            "document_id": "kafka-runbook",
            "title": "Kafka积压处理手册",
            "content": content,
            "source": "runbooks/kafka.md",
            "metadata": {"category": "kafka"},
        },
    )
    listed = client.get("/knowledge/documents")
    detail = client.get("/knowledge/documents/kafka-runbook")

    assert imported.status_code == 201
    assert imported.json()["chunk_count"] == 2
    assert imported.json()["character_count"] == 600
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0] == imported.json()
    assert detail.status_code == 200
    assert detail.json()["content"] == content
    assert detail.json()["content_hash"] == imported.json()["content_hash"]
    assert detail.json()["embedding_model"] == "embedding-test-v1"
    assert detail.json()["chunk_size"] == 500
    assert detail.json()["chunk_overlap"] == 50


def test_reimport_atomically_removes_stale_chunks(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, database_url, _ = knowledge_client
    base = {
        "document_id": "sql-runbook",
        "title": "SQL手册",
        "source": "runbooks/sql.md",
    }
    first = client.post(
        "/knowledge/documents",
        json={**base, "content": "A" * 1200},
    )
    second = client.post(
        "/knowledge/documents",
        json={**base, "content": "新版内容"},
    )

    assert first.status_code == 201
    assert first.json()["chunk_count"] == 3
    assert second.status_code == 200
    assert second.json()["chunk_count"] == 1
    with Session(create_engine(database_url)) as session:
        rows = session.scalars(
            select(KnowledgeChunkRecord).where(
                KnowledgeChunkRecord.document_id == "sql-runbook"
            )
        ).all()
    assert [row.chunk_id for row in rows] == ["sql-runbook:0"]
    assert rows[0].content == "新版内容"


def test_knowledge_api_requires_embedding_configuration(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'no-provider.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    verifier = StaticAccessTokenVerifier(
        {"token": AuthenticatedActor(actor_id="editor")}
    )
    with TestClient(
        create_app(database_url=database_url, token_verifier=verifier)
    ) as client:
        listed = client.get(
            "/knowledge/documents",
            headers={"Authorization": "Bearer token"},
        )
        response = client.post(
            "/knowledge/documents",
            headers={"Authorization": "Bearer token"},
            json={
                "document_id": "doc",
                "title": "Doc",
                "content": "content",
                "source": "doc.md",
            },
        )

    assert listed.status_code == 200
    assert listed.json()["total"] == 0
    assert response.status_code == 503
    assert response.json()["code"] == "EMBEDDING_PROVIDER_UNAVAILABLE"


def test_knowledge_document_rejects_empty_content(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, _, _ = knowledge_client
    response = client.post(
        "/knowledge/documents",
        json={
            "document_id": "empty",
            "title": "Empty",
            "content": "",
            "source": "empty.md",
        },
    )

    assert response.status_code == 422


def test_unknown_knowledge_document_returns_404(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, _, _ = knowledge_client
    response = client.get("/knowledge/documents/missing")

    assert response.status_code == 404
    assert response.json()["code"] == "KNOWLEDGE_DOCUMENT_NOT_FOUND"


def test_identical_reimport_skips_embedding(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, _, provider = knowledge_client
    body = {
        "document_id": "stable-doc",
        "title": "Stable",
        "content": "same content",
        "source": "stable.md",
        "metadata": {"team": "data"},
    }

    first = client.post("/knowledge/documents", json=body)
    second = client.post("/knowledge/documents", json=body)

    assert first.status_code == 201
    assert second.status_code == 200
    assert len(provider.calls) == 1
    assert second.json()["updated_at"] == first.json()["updated_at"]


def test_metadata_only_update_reuses_vectors_and_updates_chunks(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, database_url, provider = knowledge_client
    original = {
        "document_id": "metadata-doc",
        "title": "Old title",
        "content": "unchanged content",
        "source": "old.md",
        "metadata": {"owner": "old"},
    }
    client.post("/knowledge/documents", json=original)

    updated = client.post(
        "/knowledge/documents",
        json={
            **original,
            "title": "New title",
            "source": "new.md",
            "metadata": {"owner": "new"},
        },
    )

    assert updated.status_code == 200
    assert len(provider.calls) == 1
    with Session(create_engine(database_url)) as session:
        chunk = session.scalar(
            select(KnowledgeChunkRecord).where(
                KnowledgeChunkRecord.document_id == "metadata-doc"
            )
        )
    assert chunk is not None
    assert chunk.source == "new.md"
    assert chunk.chunk_metadata == {
        "owner": "new",
        "document_title": "New title",
    }


def test_content_change_rebuilds_embeddings(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, _, provider = knowledge_client
    base = {
        "document_id": "changing-doc",
        "title": "Changing",
        "source": "changing.md",
    }
    client.post(
        "/knowledge/documents",
        json={**base, "content": "version one"},
    )
    client.post(
        "/knowledge/documents",
        json={**base, "content": "version two"},
    )

    assert len(provider.calls) == 2


def test_delete_document_removes_original_and_all_vectors_atomically(
    knowledge_client: tuple[TestClient, str, DeterministicEmbeddingProvider],
) -> None:
    client, database_url, _ = knowledge_client
    imported = client.post(
        "/knowledge/documents",
        json={
            "document_id": "delete-me",
            "title": "Delete Me",
            "content": "A" * 700,
            "source": "delete.md",
        },
    )
    assert imported.status_code == 201
    assert imported.json()["chunk_count"] == 2

    deleted = client.delete("/knowledge/documents/delete-me")

    assert deleted.status_code == 204
    assert client.get("/knowledge/documents/delete-me").status_code == 404
    assert client.get("/knowledge/documents").json()["total"] == 0
    with Session(create_engine(database_url)) as session:
        chunks = session.scalars(
            select(KnowledgeChunkRecord).where(
                KnowledgeChunkRecord.document_id == "delete-me"
            )
        ).all()
    assert chunks == []


def test_delete_unknown_document_returns_404_without_embedding_provider(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'delete-missing.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    verifier = StaticAccessTokenVerifier(
        {"token": AuthenticatedActor(actor_id="editor")}
    )
    with TestClient(
        create_app(database_url=database_url, token_verifier=verifier)
    ) as client:
        response = client.delete(
            "/knowledge/documents/missing",
            headers={"Authorization": "Bearer token"},
        )

    assert response.status_code == 404
    assert response.json()["code"] == "KNOWLEDGE_DOCUMENT_NOT_FOUND"
