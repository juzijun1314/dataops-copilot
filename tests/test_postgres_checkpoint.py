import pytest

from app.agents.postgres_checkpoint import _to_psycopg_url


def test_sqlalchemy_psycopg_url_is_converted_for_psycopg_pool() -> None:
    assert _to_psycopg_url(
        "postgresql+psycopg://user:password@db:5432/app"
    ) == "postgresql://user:password@db:5432/app"


def test_checkpoint_runtime_rejects_non_postgres_url() -> None:
    with pytest.raises(ValueError, match="PostgreSQL"):
        _to_psycopg_url("sqlite:///tasks.db")
