from uuid import UUID

from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=False,
    name="app.tasks.events.handle_task_created",
)
def handle_task_created(task_id: str) -> dict[str, str]:
    """Handle the durable task-created notification.

    Creation is already committed by the API transaction.  This event task is
    intentionally a lightweight hook for audit/metrics/integration consumers;
    it must not create the Task again or start execution.
    """
    parsed_task_id = UUID(task_id)
    return {"task_id": str(parsed_task_id), "event": "task.created"}


__all__ = ["handle_task_created"]
