"""Celery Beat composition root without Worker-only Agent resources."""

from app.evaluation.dispatch_task import DISPATCH_TASK_NAME
from app.evaluation.reconcile_task import RECONCILE_TASK_NAME
from app.tasks.celery_app import celery_app
from app.tasks.outbox_task import OUTBOX_DISPATCH_TASK_NAME


celery_app.conf.beat_schedule = {
    "dispatch-pending-task-outbox": {
        "task": OUTBOX_DISPATCH_TASK_NAME,
        "schedule": 1.0,
    },
    "dispatch-pending-evaluation-cases": {
        "task": DISPATCH_TASK_NAME,
        "schedule": 5.0,
    },
    "reconcile-active-evaluation-runs": {
        "task": RECONCILE_TASK_NAME,
        "schedule": 2.0,
    },
}

app = celery_app


__all__ = ["app"]
