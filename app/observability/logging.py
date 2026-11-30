import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any


_log_context: ContextVar[dict[str, Any]] = ContextVar(
    "log_context",
    default={},
)

_STANDARD_RECORD_FIELDS = set(
    logging.LogRecord(
        name="",
        level=0,
        pathname="",
        lineno=0,
        msg="",
        args=(),
        exc_info=None,
    ).__dict__
) | {"message", "asctime"}

_SENSITIVE_FIELD_NAMES = {
    "api_key",
    "apikey",
    "authorization",
    "client_secret",
    "cookie",
    "credential",
    "credentials",
    "password",
    "passwd",
    "private_key",
    "refresh_token",
    "secret",
    "set_cookie",
    "token",
}
_REDACTED = "[REDACTED]"


def get_log_context() -> dict[str, Any]:
    return dict(_log_context.get())


@contextmanager
def bind_log_context(**values: Any) -> Iterator[None]:
    """Add fields to the current execution context and restore it on exit."""
    context = {**_log_context.get(), **values}
    token = _log_context.set(context)
    try:
        yield
    finally:
        _log_context.reset(token)


def _is_sensitive_field(key: object) -> bool:
    normalized = str(key).strip().lower().replace("-", "_").replace(" ", "_")
    leaf = normalized.rsplit(".", maxsplit=1)[-1]
    return (
        leaf in _SENSITIVE_FIELD_NAMES
        or leaf.endswith("_password")
        or leaf.endswith("_secret")
        or leaf.endswith("_token")
    )


def redact_sensitive_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                _REDACTED
                if _is_sensitive_field(key)
                else redact_sensitive_fields(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_sensitive_fields(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **get_log_context(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_FIELDS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(
            redact_sensitive_fields(payload),
            ensure_ascii=False,
            default=str,
        )


def configure_logging(level: str = "INFO") -> None:
    """Configure JSON output for project loggers without replacing root handlers."""
    numeric_level = getattr(logging, level.upper(), None)
    if not isinstance(numeric_level, int):
        raise ValueError(f"invalid log level: {level}")

    app_logger = logging.getLogger("app")
    app_logger.setLevel(numeric_level)
    app_logger.propagate = False
    for handler in app_logger.handlers:
        if getattr(handler, "_dataops_json_handler", False):
            handler.setLevel(numeric_level)
            return

    handler = logging.StreamHandler()
    handler.setLevel(numeric_level)
    handler.setFormatter(JsonFormatter())
    handler._dataops_json_handler = True  # type: ignore[attr-defined]
    app_logger.addHandler(handler)
