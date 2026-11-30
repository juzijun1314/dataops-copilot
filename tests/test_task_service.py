from uuid import UUID, uuid4

import pytest

from app.tasks.models import Task, TaskCreate, TaskEvent, TaskStatus, TaskTransition
from app.tasks.repository import IdempotencyKeyConflictError, InMemoryTaskRepository
from app.tasks.service import TaskService, TaskVersionConflictError


class RacingTaskRepository(InMemoryTaskRepository):
    def __init__(self) -> None:
        super().__init__()
        self._should_bump_before_conditional_update = True

    def transition_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
    ) -> bool:
        if self._should_bump_before_conditional_update:
            self._should_bump_before_conditional_update = False
            task = self.get(task_id)
            assert task is not None
            self.save(task.model_copy(update={"version": task.version + 1}))

        return super().transition_if_version_matches(
            task_id,
            from_status,
            target_status,
            expected_version,
        )


class FailingEventRepository(InMemoryTaskRepository):
    def save_event(self, event: TaskEvent) -> None:
        raise RuntimeError("event write failed")


class FailingOutboxRepository(InMemoryTaskRepository):
    def save_outbox(self, message) -> None:
        raise RuntimeError("outbox write failed")


class RacingCreateRepository(InMemoryTaskRepository):
    def __init__(self) -> None:
        super().__init__()
        self._should_create_conflict = True

    def create_with_event(self, task: Task, event: TaskEvent) -> None:
        if self._should_create_conflict and task.idempotency_key is not None:
            self._should_create_conflict = False
            winning_task = task.model_copy(
                update={"id": uuid4(), "name": "winning-task"}
            )
            winning_event = event.model_copy(
                update={"task_id": winning_task.id}
            )
            super().create_with_event(winning_task, winning_event)
            raise IdempotencyKeyConflictError(task.idempotency_key)

        super().create_with_event(task, event)


def test_create_rolls_back_task_when_event_write_fails() -> None:
    repository = FailingEventRepository()
    service = TaskService(repository)

    with pytest.raises(RuntimeError, match="event write failed"):
        service.create(TaskCreate(name="broken-task"))

    assert repository.count() == 0


def test_create_writes_outbox_message() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)

    task = service.create(TaskCreate(name="outbox-task")).task

    assert len(task.trace_id) == 32
    messages = repository.list_unpublished_outbox()
    assert len(messages) == 1
    assert messages[0].task_id == task.id
    assert messages[0].event_type == "task.created"
    assert messages[0].payload == {"task_id": str(task.id)}


def test_transition_to_queued_writes_execute_outbox_atomically() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    task = service.create(TaskCreate(name="queued-task")).task

    queued = service.transition(
        task.id,
        TaskTransition(
            target_status=TaskStatus.QUEUED,
            expected_version=task.version,
        ),
    )

    assert queued.status is TaskStatus.QUEUED
    messages = repository.list_unpublished_outbox()
    assert [message.event_type for message in messages] == [
        "task.created",
        "task.execute",
    ]
    assert messages[1].payload == {"task_id": str(task.id)}


def test_create_rolls_back_task_and_event_when_outbox_write_fails() -> None:
    repository = FailingOutboxRepository()
    service = TaskService(repository)

    with pytest.raises(RuntimeError, match="outbox write failed"):
        service.create(TaskCreate(name="broken-outbox-task"))

    assert repository.count() == 0


def test_create_returns_existing_task_when_idempotency_key_wins_race() -> None:
    repository = RacingCreateRepository()
    service = TaskService(repository)

    result = service.create(
        TaskCreate(name="losing-task", idempotency_key="create-task-1")
    )
    task = result.task

    assert not result.created
    assert task.name == "winning-task"
    assert task.idempotency_key == "create-task-1"
    assert repository.count() == 1
    assert len(repository.list_events(task.id)) == 1


def test_create_with_same_idempotency_key_reuses_trace_id() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    command = TaskCreate(
        name="diagnose-task",
        idempotency_key="trace-request-1",
    )

    first = service.create(command)
    second = service.create(command)

    assert first.created
    assert not second.created
    assert second.task.id == first.task.id
    assert second.task.trace_id == first.task.trace_id


def test_task_actor_is_server_owned_and_scopes_idempotency() -> None:
    repository = InMemoryTaskRepository()
    service = TaskService(repository)
    command = TaskCreate(
        name="actor-task",
        payload={"user_id": "forged-admin"},
        idempotency_key="actor-operation-1",
    )

    created = service.create(command, actor_id="user-123")

    assert created.task.actor_id == "user-123"
    assert created.task.payload["user_id"] == "forged-admin"
    with pytest.raises(IdempotencyKeyConflictError):
        service.create(command, actor_id="user-456")


def test_transition_detects_version_change_during_update() -> None:
    repository = RacingTaskRepository()
    service = TaskService(repository)
    task = service.create(TaskCreate(name="race-task")).task

    with pytest.raises(TaskVersionConflictError) as exc_info:
        service.transition(
            task.id,
            TaskTransition(target_status=TaskStatus.QUEUED, expected_version=1),
        )

    assert exc_info.value.current_version == 2
    assert exc_info.value.expected_version == 1
