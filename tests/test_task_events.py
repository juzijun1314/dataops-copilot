from uuid import uuid4

from app.tasks.celery_app import celery_app
from app.tasks.events import handle_task_created


def test_task_created_handler_is_registered_and_does_not_create_task() -> None:
    task_id = uuid4()

    result = handle_task_created.run(str(task_id))

    assert result == {"task_id": str(task_id), "event": "task.created"}
    registered = celery_app.tasks["app.tasks.events.handle_task_created"]
    assert registered.name == handle_task_created.name
    assert registered.run(str(task_id)) == result
