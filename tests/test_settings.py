from app.main import create_app
from app.core.settings import (
    DEFAULT_APP_TITLE,
    DEFAULT_CELERY_BROKER_URL,
    DEFAULT_DATABASE_URL,
    DEFAULT_POSTGRES_DATABASE_URL,
    Settings,
    load_settings,
    validate_api_startup,
    validate_worker_startup,
)
import pytest


def test_load_settings_uses_defaults(monkeypatch) -> None:
    monkeypatch.delenv("APP_TITLE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    monkeypatch.delenv("OTEL_SERVICE_NAME", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)

    settings = load_settings()

    assert settings.app_title == DEFAULT_APP_TITLE
    assert settings.database_url == DEFAULT_DATABASE_URL
    assert settings.celery_broker_url == DEFAULT_CELERY_BROKER_URL
    assert settings.otel_service_name == "dataops-copilot-api"
    assert settings.otel_exporter_otlp_traces_endpoint == ""


def test_load_settings_reads_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_TITLE", "Custom Learning API")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./custom.db")
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://redis.internal:6379/4")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "custom-api")
    monkeypatch.setenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "http://collector:4318/v1/traces",
    )
    monkeypatch.setenv("TASK_RETRY_ALLOWED_ACTOR_IDS", "alice, bob ,")

    settings = load_settings()

    assert settings.app_title == "Custom Learning API"
    assert settings.database_url == "sqlite:///./custom.db"
    assert settings.celery_broker_url == "redis://redis.internal:6379/4"
    assert settings.otel_service_name == "custom-api"
    assert settings.otel_exporter_otlp_traces_endpoint == (
        "http://collector:4318/v1/traces"
    )
    assert settings.task_retry_allowed_actor_ids == frozenset({"alice", "bob"})


def test_postgres_database_url_uses_psycopg_driver() -> None:
    assert DEFAULT_POSTGRES_DATABASE_URL.startswith("postgresql+psycopg://")
    assert "dataops_copilot" in DEFAULT_POSTGRES_DATABASE_URL


def test_create_app_uses_settings_title() -> None:
    app = create_app(
        settings=Settings(
            app_title="Configured API",
            database_url="sqlite://",
        )
    )

    assert app.title == "Configured API"


def test_production_startup_validation_is_fail_closed() -> None:
    settings = Settings(app_environment="production", database_url="sqlite://")

    with pytest.raises(RuntimeError, match="JWT/JWKS"):
        validate_api_startup(settings)
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        validate_worker_startup(settings)


def test_production_startup_accepts_complete_external_configuration() -> None:
    settings = Settings(
        app_environment="production",
        database_url="postgresql+psycopg://user:pass@db/app",
        deepseek_api_key="configured",
        operational_data_base_url="https://ops.example.test",
        operational_data_api_key="configured-ops-key",
        auth_jwks_url="https://issuer.example.test/jwks.json",
        auth_issuer="https://issuer.example.test",
        auth_audience="dataops-api",
    )

    validate_api_startup(settings)
    validate_worker_startup(settings)


def test_production_worker_requires_operational_data_api_key() -> None:
    settings = Settings(
        app_environment="production",
        database_url="postgresql+psycopg://user:pass@db/app",
        deepseek_api_key="configured",
        operational_data_base_url="https://ops.example.test",
    )

    with pytest.raises(RuntimeError, match="OPERATIONAL_DATA_API_KEY"):
        validate_worker_startup(settings)
