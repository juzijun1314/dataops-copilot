from uuid import uuid4

from app.tasks.models import (
    TaskApproval,
    TaskAttemptStatus,
    TaskCreate,
    TaskStatus,
    TaskTransition,
)
from app.tasks.repository import InMemoryTaskRepository
from app.tasks.service import TaskService


def test_approval_atomically_requeues_and_creates_execute_outbox() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    created = service.create(TaskCreate(name="approval-task", payload={"query": "q"}))
    queued = service.transition(
        created.task.id,
        TaskTransition(
            target_status=TaskStatus.QUEUED,
            expected_version=created.task.version,
        ),
    )
    claim = service.claim_for_execution(
        queued.id, queued.version, uuid4()
    )
    assert claim is not None
    service.finish_execution(
        task_id=queued.id,
        expected_task_version=claim.task.version,
        attempt_id=claim.attempt.id,
        lease_token=claim.attempt.lease_token,
        attempt_status=TaskAttemptStatus.PAUSED,
        target_task_status=TaskStatus.WAITING_APPROVAL,
    )

    resumed = service.approve(
        queued.id,
        TaskApproval(approved=True, reason="confirmed"),
    )

    assert resumed.status is TaskStatus.QUEUED
    assert resumed.payload["approved"] is True
    assert resumed.payload["reason"] == "confirmed"
    outbox = repository.list_unpublished_outbox()
    assert [message.event_type for message in outbox] == [
        "task.created",
        "task.execute",
        "task.execute",
    ]


def test_rejected_approval_cancels_without_execute_outbox() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    created = service.create(TaskCreate(name="reject-task"))
    queued = service.transition(
        created.task.id,
        TaskTransition(target_status=TaskStatus.QUEUED, expected_version=1),
    )
    claim = service.claim_for_execution(queued.id, queued.version, uuid4())
    assert claim is not None
    service.finish_execution(
        task_id=queued.id,
        expected_task_version=claim.task.version,
        attempt_id=claim.attempt.id,
        lease_token=claim.attempt.lease_token,
        attempt_status=TaskAttemptStatus.PAUSED,
        target_task_status=TaskStatus.WAITING_APPROVAL,
    )

    cancelled = service.approve(
        queued.id,
        TaskApproval(approved=False, reason="用户拒绝"),
    )

    assert cancelled.status is TaskStatus.CANCELLED
    assert cancelled.payload["approved"] is False
    assert [m.event_type for m in repository.list_unpublished_outbox()] == [
        "task.created",
        "task.execute",
    ]
