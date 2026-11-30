from celery import Celery

from app.core.settings import get_settings


settings = get_settings()

celery_app = Celery(
    "dataops_copilot",
    broker=settings.celery_broker_url,
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    enable_utc=True,
    task_routes={
        "app.tasks.events.*": {"queue": "task-events"},
        "app.tasks.worker.*": {"queue": "task-execution"},
        "app.tasks.outbox.*": {"queue": "task-execution"},
        "app.evaluation.*": {"queue": "task-execution"},
    },
)

# Import task modules so Celery registers their names when this app is loaded.
from app.tasks import events as _events  # noqa: E402,F401
