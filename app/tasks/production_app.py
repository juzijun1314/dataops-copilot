"""Celery Worker/Beat composition root used by container processes."""

import atexit
from threading import Lock

from celery.signals import worker_shutdown

from app.agents.postgres_checkpoint import PostgresCheckpointRuntime
from app.agents.tools import ToolRegistry
from app.core.settings import get_settings, validate_worker_startup
from app.diagnostics.incidents import (
    HttpOperationalDataProvider,
    build_default_incident_catalog,
)
from app.diagnostics.tools import make_diagnostic_tools
from app.diagnostics.tools import make_retry_task_tool
from app.security.authorization import AllowlistedAuthorizationService
from app.security.audit_repository import SqlAlchemyToolAuditRepository
from app.tasks.celery_app import celery_app
from app.tasks.worker_app import build_worker_runtime


def diagnostic_tool_provider_factory(session_factory, _tracer) -> ToolRegistry:
    provider = (
        HttpOperationalDataProvider(
            settings.operational_data_base_url,
            api_key=settings.operational_data_api_key,
        )
        if settings.operational_data_base_url
        else build_default_incident_catalog()
    )
    return ToolRegistry(
        [
            *make_diagnostic_tools(
                provider,
                AllowlistedAuthorizationService(
                    {"task:read": set(settings.task_read_allowed_actor_ids)}
                ),
            ),
            make_retry_task_tool(
                provider,
                AllowlistedAuthorizationService(
                    {"task:retry": set(settings.task_retry_allowed_actor_ids)}
                ),
                SqlAlchemyToolAuditRepository(session_factory),
            ),
        ]
    )


settings = get_settings()
validate_worker_startup(settings)
checkpoint_runtime = PostgresCheckpointRuntime(settings.database_url)
try:
    runtime = build_worker_runtime(
        settings,
        diagnostic_tool_provider_factory,
        celery_app,
        checkpointer=checkpoint_runtime.checkpointer,
        store=checkpoint_runtime.store,
        approval_required_tools=frozenset({"retry_task"}),
        async_runner=checkpoint_runtime.run,
        thread_lock=checkpoint_runtime.thread_lock,
    )
except BaseException:
    checkpoint_runtime.close()
    raise
app = runtime.app

_close_lock = Lock()
_closed = False


def close_runtime(**_kwargs) -> None:
    global _closed
    with _close_lock:
        if _closed:
            return
        _closed = True
        checkpoint_runtime.close()
        runtime.close()


worker_shutdown.connect(close_runtime, weak=False)
atexit.register(close_runtime)


__all__ = ["app", "checkpoint_runtime", "close_runtime", "runtime"]
