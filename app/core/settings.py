from functools import lru_cache
from os import getenv
from pathlib import Path
import tomllib

from pydantic import BaseModel, Field


DEFAULT_APP_TITLE = "DataOps Copilot Learning API"
DEFAULT_DATABASE_URL = "sqlite:///./tasks.db"
DEFAULT_POSTGRES_DATABASE_URL = (
    "postgresql+psycopg://dataops:dataops@localhost:5432/dataops_copilot"
)
DEFAULT_CELERY_BROKER_URL = "redis://localhost:6379/0"
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_LLM_CONFIG_PATH = "config/llm.toml"


class Settings(BaseModel):
    app_title: str = Field(default=DEFAULT_APP_TITLE, min_length=1)
    database_url: str = Field(default=DEFAULT_DATABASE_URL, min_length=1)
    celery_broker_url: str = Field(
        default=DEFAULT_CELERY_BROKER_URL,
        min_length=1,
    )
    deepseek_api_key: str = ""
    deepseek_base_url: str = DEFAULT_DEEPSEEK_BASE_URL
    deepseek_model: str = DEFAULT_DEEPSEEK_MODEL
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = ""
    local_access_token: str = ""
    llm_config_path: str = DEFAULT_LLM_CONFIG_PATH
    log_level: str = Field(default="INFO", min_length=1)
    otel_service_name: str = Field(
        default="dataops-copilot-api",
        min_length=1,
    )
    otel_exporter_otlp_traces_endpoint: str = ""
    max_active_agent_runs_per_actor: int = Field(default=10, ge=1)


def load_settings() -> Settings:
    config_path = Path(getenv("LLM_CONFIG_PATH", DEFAULT_LLM_CONFIG_PATH))
    file_values: dict[str, str] = {}
    if config_path.is_file():
        with config_path.open("rb") as config_file:
            raw = tomllib.load(config_file)
        llm = raw.get("llm", {})
        if not isinstance(llm, dict):
            raise ValueError("[llm] section in LLM config must be a table")
        for key in ("api_key", "base_url", "model"):
            value = llm.get(key)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"llm.{key} must be a string")
            if isinstance(value, str):
                file_values[key] = value

    return Settings(
        app_title=getenv("APP_TITLE", DEFAULT_APP_TITLE),
        database_url=getenv("DATABASE_URL", DEFAULT_DATABASE_URL),
        celery_broker_url=getenv(
            "CELERY_BROKER_URL",
            DEFAULT_CELERY_BROKER_URL,
        ),
        deepseek_api_key=getenv(
            "DEEPSEEK_API_KEY", file_values.get("api_key", "")
        ),
        deepseek_base_url=getenv(
            "DEEPSEEK_BASE_URL",
            file_values.get("base_url", DEFAULT_DEEPSEEK_BASE_URL),
        ),
        deepseek_model=getenv(
            "DEEPSEEK_MODEL", file_values.get("model", DEFAULT_DEEPSEEK_MODEL)
        ),
        embedding_api_key=getenv("EMBEDDING_API_KEY", ""),
        embedding_base_url=getenv("EMBEDDING_BASE_URL", ""),
        embedding_model=getenv("EMBEDDING_MODEL", ""),
        local_access_token=getenv("LOCAL_ACCESS_TOKEN", ""),
        llm_config_path=str(config_path),
        log_level=getenv("LOG_LEVEL", "INFO"),
        otel_service_name=getenv(
            "OTEL_SERVICE_NAME",
            "dataops-copilot-api",
        ),
        otel_exporter_otlp_traces_endpoint=getenv(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "",
        ),
        max_active_agent_runs_per_actor=int(
            getenv("MAX_ACTIVE_AGENT_RUNS_PER_ACTOR", "10")
        ),
    )


@lru_cache
def get_settings() -> Settings:
    return load_settings()
