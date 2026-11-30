from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.observability.propagation import inject_current_trace_context
from app.tasks.models import (
    Task,
    TaskCreate,
    TaskAttemptStatus,
    TaskEvent,
    TaskOutboxMessage,
    TaskExecutionClaim,
    TaskResult,
    TaskPage,
    TaskStatus,
    TaskTransition,
    TaskApproval,
)
from app.tasks.repository import IdempotencyKeyConflictError, TaskRepository


class TaskNotFoundError(Exception):
    def __init__(self, task_id: UUID) -> None:
        self.task_id = task_id
        super().__init__(f"Task {task_id} was not found")


class InvalidTransitionError(Exception):
    def __init__(self, current: TaskStatus, target: TaskStatus) -> None:
        self.current = current
        self.target = target
        super().__init__(f"Cannot transition task from {current} to {target}")


class TaskVersionConflictError(Exception):
    def __init__(self, current_version: int, expected_version: int) -> None:
        self.current_version = current_version
        self.expected_version = expected_version
        super().__init__(
            f"Task version is {current_version}, but request expected {expected_version}"
        )


@dataclass(frozen=True)
class TaskCreateResult:
    task: Task
    created: bool


ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.CREATED: {TaskStatus.QUEUED, TaskStatus.CANCELLED},
    TaskStatus.QUEUED: {TaskStatus.RUNNING, TaskStatus.CANCELLED},
    TaskStatus.RUNNING: {
        TaskStatus.CANCEL_REQUESTED,
        TaskStatus.RETRYING,
        TaskStatus.SUCCESS,
        TaskStatus.FAILED,
        TaskStatus.TIMEOUT,
        TaskStatus.WAITING_APPROVAL,
    },
    TaskStatus.CANCEL_REQUESTED: {TaskStatus.CANCELLED},
    TaskStatus.WAITING_APPROVAL: {
        TaskStatus.QUEUED,
        TaskStatus.CANCELLED,
    },
    TaskStatus.RETRYING: {
        TaskStatus.RUNNING,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    },
    TaskStatus.SUCCESS: set(),
    TaskStatus.FAILED: set(),
    TaskStatus.TIMEOUT: set(),
    TaskStatus.CANCELLED: set(),
}


class TaskService:
    def __init__(self, repository: TaskRepository) -> None:
        self._repository = repository

    def create(
        self,
        command: TaskCreate,
        *,
        actor_id: str | None = None,
    ) -> TaskCreateResult:
        if command.idempotency_key is not None:
            existing_task = self._repository.get_by_idempotency_key(
                command.idempotency_key
            )
            if existing_task is not None:
                if existing_task.actor_id != actor_id:
                    raise IdempotencyKeyConflictError(command.idempotency_key)
                return TaskCreateResult(task=existing_task, created=False)

        now = datetime.now(UTC).replace(tzinfo=None)
        task = Task(
            id=uuid4(),
            trace_id=uuid4().hex,
            name=command.name,
            payload=command.payload,
            actor_id=actor_id,
            idempotency_key=command.idempotency_key,
            status=TaskStatus.CREATED,
            version=1,
            created_at=now,
            updated_at=now,
        )
        event = TaskEvent(
            task_id=task.id,
            from_status=None,
            to_status=task.status,
            version=task.version,
            created_at=task.created_at,
        )
        outbox_message = TaskOutboxMessage(
            task_id=task.id,
            event_type="task.created",
            payload=inject_current_trace_context(
                {"task_id": str(task.id)}
            ),
            available_at=now,
            created_at=now,
        )
        try:
            self._repository.create_with_event_and_outbox(
                task,
                event,
                outbox_message,
            )
        except IdempotencyKeyConflictError:
            if command.idempotency_key is None:
                raise

            existing_task = self._repository.get_by_idempotency_key(
                command.idempotency_key
            )
            if existing_task is None:
                raise
            if existing_task.actor_id != actor_id:
                raise

            return TaskCreateResult(task=existing_task, created=False)

        return TaskCreateResult(task=task, created=True)

    def get(self, task_id: UUID) -> Task:
        task = self._repository.get(task_id)
        if task is None:
            raise TaskNotFoundError(task_id)
        return task

    def find_by_idempotency_key(self, idempotency_key: str) -> Task | None:
        return self._repository.get_by_idempotency_key(idempotency_key)

    def list(
        self,
        status: TaskStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> TaskPage:
        return TaskPage(
            items=self._repository.list(status, limit, offset),
            total=self._repository.count(status),
            limit=limit,
            offset=offset,
        )

    def transition(self, task_id: UUID, command: TaskTransition) -> Task:
        current_task = self.get(task_id)
        if command.expected_version != current_task.version:
            raise TaskVersionConflictError(
                current_version=current_task.version,
                expected_version=command.expected_version,
            )

        if command.target_status not in ALLOWED_TRANSITIONS[current_task.status]:
            raise InvalidTransitionError(current_task.status, command.target_status)

        if command.target_status == TaskStatus.QUEUED:
            now = datetime.now(UTC).replace(tzinfo=None)
            did_update = self._repository.transition_with_outbox_if_version_matches(
                task_id=task_id,
                from_status=current_task.status,
                target_status=command.target_status,
                expected_version=command.expected_version,
                outbox_message=TaskOutboxMessage(
                    task_id=task_id,
                    event_type="task.execute",
                    payload=inject_current_trace_context(
                        {"task_id": str(task_id)}
                    ),
                    available_at=now,
                    created_at=now,
                ),
            )
        else:
            did_update = self._repository.transition_if_version_matches(
                task_id=task_id,
                from_status=current_task.status,
                target_status=command.target_status,
                expected_version=command.expected_version,
            )
        if not did_update:
            latest_task = self.get(task_id)
            raise TaskVersionConflictError(
                current_version=latest_task.version,
                expected_version=command.expected_version,
            )

        return self.get(task_id)

    def cancel(self, task_id: UUID) -> Task:
        current_task = self.get(task_id)
        if current_task.status in {
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.CANCELLED,
        }:
            return current_task

        command = TaskTransition(
            target_status=(
                TaskStatus.CANCEL_REQUESTED
                if current_task.status is TaskStatus.RUNNING
                else TaskStatus.CANCELLED
            ),
            expected_version=current_task.version,
        )
        return self.transition(task_id, command)

    def confirm_cancellation(
        self,
        task_id: UUID,
        attempt_id: UUID,
        lease_token: UUID,
    ) -> Task:
        current_task = self.get(task_id)
        if current_task.status is TaskStatus.CANCELLED:
            return current_task
        if current_task.status is not TaskStatus.CANCEL_REQUESTED:
            raise InvalidTransitionError(
                current_task.status,
                TaskStatus.CANCELLED,
            )
        return self.finish_execution(
            task_id=task_id,
            expected_task_version=current_task.version,
            attempt_id=attempt_id,
            lease_token=lease_token,
            attempt_status=TaskAttemptStatus.CANCELLED,
            target_task_status=TaskStatus.CANCELLED,
            last_error="cancelled by user",
            from_task_status=TaskStatus.CANCEL_REQUESTED,
        )

    def approve(self, task_id: UUID, command: TaskApproval) -> Task:
        current_task = self.get(task_id)
        if current_task.status is not TaskStatus.WAITING_APPROVAL:
            raise InvalidTransitionError(
                current_task.status, TaskStatus.QUEUED
            )
        if not command.approved:
            return self.reject(task_id, command)
        now = datetime.now(UTC).replace(tzinfo=None)
        did_update = self._repository.approve_and_queue_if_version_matches(
            task_id=task_id,
            expected_version=current_task.version,
            approval_payload={
                "approved": True,
                "reason": command.reason,
            },
            outbox_message=TaskOutboxMessage(
                task_id=task_id,
                event_type="task.execute",
                payload=inject_current_trace_context(
                    {"task_id": str(task_id)}
                ),
                available_at=now,
                created_at=now,
            ),
        )
        if not did_update:
            latest_task = self.get(task_id)
            raise TaskVersionConflictError(
                current_version=latest_task.version,
                expected_version=current_task.version,
            )
        return self.get(task_id)

    def reject(self, task_id: UUID, command: TaskApproval) -> Task:
        current_task = self.get(task_id)
        if current_task.status is not TaskStatus.WAITING_APPROVAL:
            raise InvalidTransitionError(
                current_task.status, TaskStatus.CANCELLED
            )
        did_update = self._repository.reject_approval_if_version_matches(
            task_id=task_id,
            expected_version=current_task.version,
            rejection_payload={
                "approved": False,
                "reason": command.reason,
            },
        )
        if not did_update:
            latest_task = self.get(task_id)
            raise TaskVersionConflictError(
                current_version=latest_task.version,
                expected_version=current_task.version,
            )
        return self.get(task_id)

    def claim_for_execution(
        self,
        task_id: UUID,
        expected_version: int,
        lease_token: UUID,
    ) -> TaskExecutionClaim | None:
        current_task = self.get(task_id)
        if current_task.status not in {TaskStatus.QUEUED, TaskStatus.RETRYING}:
            return None
        return self._repository.claim_for_execution(
            task_id=task_id,
            from_status=current_task.status,
            expected_version=expected_version,
            lease_token=lease_token,
            now=datetime.now(UTC).replace(tzinfo=None),
        )

    def finish_execution(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        last_error: str | None = None,
        from_task_status: TaskStatus = TaskStatus.RUNNING,
    ) -> Task:
        did_finish = self._repository.finish_execution(
            task_id=task_id,
            expected_task_version=expected_task_version,
            attempt_id=attempt_id,
            lease_token=lease_token,
            attempt_status=attempt_status,
            target_task_status=target_task_status,
            finished_at=datetime.now(UTC).replace(tzinfo=None),
            last_error=last_error,
            from_task_status=from_task_status,
        )
        if not did_finish:
            latest_task = self.get(task_id)
            raise TaskVersionConflictError(
                current_version=latest_task.version,
                expected_version=expected_task_version,
            )
        return self.get(task_id)

    def finish_execution_with_result(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        result: TaskResult,
    ) -> Task:
        did_finish = self._repository.finish_execution_with_result(
            task_id=task_id,
            expected_task_version=expected_task_version,
            attempt_id=attempt_id,
            lease_token=lease_token,
            attempt_status=attempt_status,
            target_task_status=target_task_status,
            result=result,
            finished_at=datetime.now(UTC).replace(tzinfo=None),
        )
        if not did_finish:
            latest_task = self.get(task_id)
            raise TaskVersionConflictError(
                current_version=latest_task.version,
                expected_version=expected_task_version,
            )
        return self.get(task_id)

    def heartbeat_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
    ) -> bool:
        return self._repository.heartbeat_attempt(
            attempt_id=attempt_id,
            lease_token=lease_token,
            heartbeat_at=datetime.now(UTC).replace(tzinfo=None),
        )

    def save_result(self, result: TaskResult) -> None:
        self._repository.save_result(result)

    def get_result(self, task_id: UUID) -> TaskResult | None:
        return self._repository.get_result(task_id)

    def list_events(self, task_id: UUID) -> list[TaskEvent]:
        self.get(task_id)
        return self._repository.list_events(task_id)
