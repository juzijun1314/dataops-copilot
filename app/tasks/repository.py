from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.orm_models import (
    TaskAttemptRecord,
    TaskEventRecord,
    TaskOutboxRecord,
    TaskRecord,
    TaskResultRecord,
)
from app.observability.propagation import inject_current_trace_context
from app.tasks.models import (
    Task,
    TaskAttempt,
    TaskAttemptStatus,
    TaskEvent,
    TaskExecutionClaim,
    TaskOutboxMessage,
    TaskResult,
    TaskStatus,
)


class IdempotencyKeyConflictError(Exception):
    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__(f"Task idempotency key {idempotency_key} already exists")


class TaskRepository(ABC):
    @abstractmethod
    def create_with_event(self, task: Task, event: TaskEvent) -> None:
        raise NotImplementedError

    @abstractmethod
    def create_with_event_and_outbox(
        self,
        task: Task,
        event: TaskEvent,
        outbox_message: TaskOutboxMessage,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def save_outbox(self, message: TaskOutboxMessage) -> None:
        raise NotImplementedError

    @abstractmethod
    def save(self, task: Task) -> None:
        raise NotImplementedError

    @abstractmethod
    def get(self, task_id: UUID) -> Task | None:
        raise NotImplementedError

    @abstractmethod
    def get_by_idempotency_key(self, idempotency_key: str) -> Task | None:
        raise NotImplementedError

    @abstractmethod
    def list(
        self,
        status: TaskStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Task]:
        raise NotImplementedError

    @abstractmethod
    def count(self, status: TaskStatus | None = None) -> int:
        raise NotImplementedError

    @abstractmethod
    def transition_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def transition_with_outbox_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def approve_and_queue_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        approval_payload: dict[str, object],
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def reject_approval_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        rejection_payload: dict[str, object],
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def save_event(self, event: TaskEvent) -> None:
        raise NotImplementedError

    @abstractmethod
    def list_events(self, task_id: UUID) -> list[TaskEvent]:
        raise NotImplementedError

    @abstractmethod
    def create_attempt(self, attempt: TaskAttempt) -> None:
        raise NotImplementedError

    @abstractmethod
    def list_attempts(self, task_id: UUID) -> list[TaskAttempt]:
        raise NotImplementedError

    @abstractmethod
    def claim_for_execution(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        expected_version: int,
        lease_token: UUID,
        now: datetime,
    ) -> TaskExecutionClaim | None:
        raise NotImplementedError

    @abstractmethod
    def finish_execution(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        finished_at: datetime,
        last_error: str | None = None,
        from_task_status: TaskStatus = TaskStatus.RUNNING,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def finish_execution_with_result(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        result: TaskResult,
        finished_at: datetime,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def heartbeat_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        heartbeat_at: datetime,
    ) -> bool:
        raise NotImplementedError

    @abstractmethod
    def list_stale_attempts(
        self,
        stale_before: datetime,
        limit: int = 100,
    ) -> list[TaskAttempt]:
        raise NotImplementedError

    @abstractmethod
    def recover_stale_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        stale_before: datetime,
        max_attempts: int,
        recovered_at: datetime,
    ) -> TaskStatus | None:
        raise NotImplementedError

    @abstractmethod
    def save_result(self, result: TaskResult) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_result(self, task_id: UUID) -> TaskResult | None:
        raise NotImplementedError


class InMemoryTaskRepository(TaskRepository):
    def __init__(self) -> None:
        self._tasks: dict[UUID, Task] = {}
        self._events: dict[UUID, TaskEvent] = {}
        self._outbox: dict[UUID, TaskOutboxMessage] = {}
        self._attempts: dict[UUID, TaskAttempt] = {}
        self._results: dict[UUID, TaskResult] = {}

    def create_with_event_and_outbox(
        self,
        task: Task,
        event: TaskEvent,
        outbox_message: TaskOutboxMessage,
    ) -> None:
        self.create_with_event(task, event)
        try:
            self.save_outbox(outbox_message)
        except Exception:
            self._tasks.pop(task.id, None)
            self._events.pop(event.id, None)
            raise

    def save(self, task: Task) -> None:
        self._tasks[task.id] = task

    def create_with_event(self, task: Task, event: TaskEvent) -> None:
        if task.idempotency_key is not None:
            existing_task = self.get_by_idempotency_key(task.idempotency_key)
            if existing_task is not None and existing_task.id != task.id:
                raise IdempotencyKeyConflictError(task.idempotency_key)

        self.save(task)
        try:
            self.save_event(event)
        except Exception:
            self._tasks.pop(task.id, None)
            self._events.pop(event.id, None)
            raise

    def get(self, task_id: UUID) -> Task | None:
        return self._tasks.get(task_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> Task | None:
        for task in self._tasks.values():
            if task.idempotency_key == idempotency_key:
                return task
        return None

    def list(
        self,
        status: TaskStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Task]:
        tasks = list(self._tasks.values())
        if status is not None:
            tasks = [task for task in tasks if task.status == status]
        return sorted(tasks, key=lambda task: task.created_at)[offset : offset + limit]

    def count(self, status: TaskStatus | None = None) -> int:
        if status is None:
            return len(self._tasks)
        return sum(1 for task in self._tasks.values() if task.status == status)

    def transition_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
    ) -> bool:
        task = self._tasks.get(task_id)
        if task is None or task.version != expected_version:
            return False

        self._tasks[task_id] = task.model_copy(
            update={
                "status": target_status,
                "version": task.version + 1,
                "updated_at": datetime.now(UTC).replace(tzinfo=None),
            }
        )
        updated_task = self._tasks[task_id]
        self.save_event(
            TaskEvent(
                task_id=task_id,
                from_status=from_status,
                to_status=target_status,
                version=updated_task.version,
                created_at=updated_task.updated_at,
            )
        )
        return True

    def transition_with_outbox_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        task_before = self._tasks.get(task_id)
        existing_event_ids = set(self._events)
        did_update = self.transition_if_version_matches(
            task_id,
            from_status,
            target_status,
            expected_version,
        )
        if not did_update:
            return False
        try:
            self.save_outbox(outbox_message)
        except Exception:
            if task_before is not None:
                self._tasks[task_id] = task_before
            for event_id in set(self._events) - existing_event_ids:
                self._events.pop(event_id, None)
            raise
        return True

    def approve_and_queue_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        approval_payload: dict[str, object],
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        task_before = self._tasks.get(task_id)
        if (
            task_before is None
            or task_before.status is not TaskStatus.WAITING_APPROVAL
            or task_before.version != expected_version
        ):
            return False
        event_ids = set(self._events)
        self._tasks[task_id] = task_before.model_copy(
            update={
                "status": TaskStatus.QUEUED,
                "version": expected_version + 1,
                "payload": {**task_before.payload, **approval_payload},
                "updated_at": datetime.now(UTC).replace(tzinfo=None),
            }
        )
        updated = self._tasks[task_id]
        try:
            self.save_event(
                TaskEvent(
                    task_id=task_id,
                    from_status=TaskStatus.WAITING_APPROVAL,
                    to_status=TaskStatus.QUEUED,
                    version=updated.version,
                    created_at=updated.updated_at,
                )
            )
            self.save_outbox(outbox_message)
        except Exception:
            self._tasks[task_id] = task_before
            for event_id in set(self._events) - event_ids:
                self._events.pop(event_id, None)
            raise
        return True

    def reject_approval_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        rejection_payload: dict[str, object],
    ) -> bool:
        task_before = self._tasks.get(task_id)
        if (
            task_before is None
            or task_before.status is not TaskStatus.WAITING_APPROVAL
            or task_before.version != expected_version
        ):
            return False
        updated = task_before.model_copy(
            update={
                "status": TaskStatus.CANCELLED,
                "version": expected_version + 1,
                "payload": {**task_before.payload, **rejection_payload},
                "updated_at": datetime.now(UTC).replace(tzinfo=None),
            }
        )
        self._tasks[task_id] = updated
        try:
            self.save_event(
                TaskEvent(
                    task_id=task_id,
                    from_status=TaskStatus.WAITING_APPROVAL,
                    to_status=TaskStatus.CANCELLED,
                    version=updated.version,
                    created_at=updated.updated_at,
                )
            )
        except Exception:
            self._tasks[task_id] = task_before
            raise
        return True

    def save_event(self, event: TaskEvent) -> None:
        self._events[event.id] = event

    def save_outbox(self, message: TaskOutboxMessage) -> None:
        self._outbox[message.id] = message

    def list_unpublished_outbox(self) -> list[TaskOutboxMessage]:
        now = datetime.now(UTC).replace(tzinfo=None)
        return [
            message
            for message in self._outbox.values()
            if (
                message.published_at is None
                and message.failed_at is None
                and message.available_at <= now
            )
        ]

    def mark_outbox_published(
        self,
        message_id: UUID,
        published_at: datetime,
    ) -> None:
        message = self._outbox[message_id]
        self._outbox[message_id] = message.model_copy(
            update={"published_at": published_at}
        )

    def mark_outbox_failed(
        self,
        message_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
        failed_at: datetime | None,
    ) -> None:
        message = self._outbox[message_id]
        self._outbox[message_id] = message.model_copy(
            update={
                "attempts": attempts,
                "available_at": available_at,
                "last_error": last_error,
                "failed_at": failed_at,
            }
        )

    def get_outbox(self, message_id: UUID) -> TaskOutboxMessage:
        return self._outbox[message_id]

    def list_events(self, task_id: UUID) -> list[TaskEvent]:
        events = [event for event in self._events.values() if event.task_id == task_id]
        return sorted(events, key=lambda event: event.created_at)

    def create_attempt(self, attempt: TaskAttempt) -> None:
        duplicate = any(
            existing.task_id == attempt.task_id
            and existing.attempt_number == attempt.attempt_number
            for existing in self._attempts.values()
        )
        if duplicate:
            raise ValueError(
                "An attempt with this task_id and attempt_number already exists"
            )
        self._attempts[attempt.id] = attempt

    def list_attempts(self, task_id: UUID) -> list[TaskAttempt]:
        attempts = [
            attempt
            for attempt in self._attempts.values()
            if attempt.task_id == task_id
        ]
        return sorted(attempts, key=lambda attempt: attempt.attempt_number)

    def claim_for_execution(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        expected_version: int,
        lease_token: UUID,
        now: datetime,
    ) -> TaskExecutionClaim | None:
        task = self._tasks.get(task_id)
        if (
            task is None
            or task.status != from_status
            or task.version != expected_version
        ):
            return None

        updated_task = task.model_copy(
            update={
                "status": TaskStatus.RUNNING,
                "version": task.version + 1,
                "updated_at": now,
            }
        )
        existing_attempts = self.list_attempts(task_id)
        next_attempt_number = max(
            (attempt.attempt_number for attempt in existing_attempts),
            default=0,
        ) + 1
        attempt = TaskAttempt(
            task_id=task_id,
            attempt_number=next_attempt_number,
            status=TaskAttemptStatus.RUNNING,
            lease_token=lease_token,
            started_at=now,
            heartbeat_at=now,
        )
        self._tasks[task_id] = updated_task
        try:
            self.save_event(
                TaskEvent(
                    task_id=task_id,
                    from_status=from_status,
                    to_status=TaskStatus.RUNNING,
                    version=updated_task.version,
                    created_at=now,
                )
            )
            self.create_attempt(attempt)
        except Exception:
            self._tasks[task_id] = task
            for event_id, event in list(self._events.items()):
                if event.task_id == task_id and event.version == updated_task.version:
                    self._events.pop(event_id)
            self._attempts.pop(attempt.id, None)
            raise
        return TaskExecutionClaim(task=updated_task, attempt=attempt)

    def finish_execution(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        finished_at: datetime,
        last_error: str | None = None,
        from_task_status: TaskStatus = TaskStatus.RUNNING,
    ) -> bool:
        task = self._tasks.get(task_id)
        attempt = self._attempts.get(attempt_id)
        if (
            task is None
            or task.status is not from_task_status
            or task.version != expected_task_version
            or attempt is None
            or attempt.task_id != task_id
            or attempt.lease_token != lease_token
            or attempt.status is not TaskAttemptStatus.RUNNING
        ):
            return False
        updated_task = task.model_copy(
            update={
                "status": target_task_status,
                "version": task.version + 1,
                "updated_at": finished_at,
            }
        )
        self._attempts[attempt_id] = attempt.model_copy(
            update={
                "status": attempt_status,
                "finished_at": finished_at,
                "heartbeat_at": finished_at,
                "last_error": last_error,
            }
        )
        self._tasks[task_id] = updated_task
        try:
            self.save_event(
                TaskEvent(
                    task_id=task_id,
                    from_status=from_task_status,
                    to_status=target_task_status,
                    version=updated_task.version,
                    created_at=finished_at,
                )
            )
        except Exception:
            self._tasks[task_id] = task
            self._attempts[attempt_id] = attempt
            raise
        return True

    def finish_execution_with_result(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        result: TaskResult,
        finished_at: datetime,
    ) -> bool:
        task_before = self._tasks.get(task_id)
        attempt_before = self._attempts.get(attempt_id)
        events_before = dict(self._events)
        results_before = dict(self._results)
        did_finish = self.finish_execution(
            task_id=task_id,
            expected_task_version=expected_task_version,
            attempt_id=attempt_id,
            lease_token=lease_token,
            attempt_status=attempt_status,
            target_task_status=target_task_status,
            finished_at=finished_at,
        )
        if not did_finish:
            return False
        try:
            self.save_result(result)
        except Exception:
            if task_before is not None:
                self._tasks[task_id] = task_before
            if attempt_before is not None:
                self._attempts[attempt_id] = attempt_before
            self._events = events_before
            self._results = results_before
            raise
        return True

    def heartbeat_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        heartbeat_at: datetime,
    ) -> bool:
        attempt = self._attempts.get(attempt_id)
        if (
            attempt is None
            or attempt.status is not TaskAttemptStatus.RUNNING
            or attempt.lease_token != lease_token
        ):
            return False
        self._attempts[attempt_id] = attempt.model_copy(
            update={"heartbeat_at": heartbeat_at}
        )
        return True

    def list_stale_attempts(
        self,
        stale_before: datetime,
        limit: int = 100,
    ) -> list[TaskAttempt]:
        attempts = [
            attempt
            for attempt in self._attempts.values()
            if attempt.status is TaskAttemptStatus.RUNNING
            and attempt.heartbeat_at <= stale_before
        ]
        return sorted(attempts, key=lambda attempt: attempt.heartbeat_at)[:limit]

    def recover_stale_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        stale_before: datetime,
        max_attempts: int,
        recovered_at: datetime,
    ) -> TaskStatus | None:
        attempt = self._attempts.get(attempt_id)
        if (
            attempt is None
            or attempt.status is not TaskAttemptStatus.RUNNING
            or attempt.lease_token != lease_token
            or attempt.heartbeat_at > stale_before
        ):
            return None
        task = self._tasks.get(attempt.task_id)
        if task is None or task.status not in {
            TaskStatus.RUNNING,
            TaskStatus.CANCEL_REQUESTED,
        }:
            return None

        cancellation_requested = task.status is TaskStatus.CANCEL_REQUESTED
        target_status = (
            TaskStatus.CANCELLED
            if cancellation_requested
            else TaskStatus.RETRYING
            if attempt.attempt_number < max_attempts
            else TaskStatus.TIMEOUT
        )
        updated_task = task.model_copy(
            update={
                "status": target_status,
                "version": task.version + 1,
                "updated_at": recovered_at,
            }
        )
        updated_attempt = attempt.model_copy(
            update={
                "status": (
                    TaskAttemptStatus.CANCELLED
                    if cancellation_requested
                    else TaskAttemptStatus.TIMED_OUT
                ),
                "finished_at": recovered_at,
                "last_error": (
                    "cancelled by user after worker lease expired"
                    if cancellation_requested
                    else "heartbeat expired"
                ),
            }
        )
        event = TaskEvent(
            task_id=task.id,
            from_status=task.status,
            to_status=target_status,
            version=updated_task.version,
            created_at=recovered_at,
        )
        outbox_message = TaskOutboxMessage(
            task_id=task.id,
            event_type="task.execute",
            payload=inject_current_trace_context(
                {"task_id": str(task.id)}
            ),
            available_at=recovered_at,
            created_at=recovered_at,
        )
        self._tasks[task.id] = updated_task
        self._attempts[attempt.id] = updated_attempt
        try:
            self.save_event(event)
            if target_status is TaskStatus.RETRYING:
                self.save_outbox(outbox_message)
        except Exception:
            self._tasks[task.id] = task
            self._attempts[attempt.id] = attempt
            self._events.pop(event.id, None)
            self._outbox.pop(outbox_message.id, None)
            raise
        return target_status

    def save_result(self, result: TaskResult) -> None:
        previous = self._results.get(result.task_id)
        if previous is not None:
            result = result.model_copy(update={"created_at": previous.created_at})
        self._results[result.task_id] = result

    def get_result(self, task_id: UUID) -> TaskResult | None:
        return self._results.get(task_id)


class SqlAlchemyTaskRepository(TaskRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, task: Task) -> None:
        record = self._session.get(TaskRecord, task.id)

        if record is None:
            record = TaskRecord(
                id=task.id,
                trace_id=task.trace_id,
                name=task.name,
                payload=task.payload,
                actor_id=task.actor_id,
                status=task.status,
                version=task.version,
                created_at=task.created_at,
                updated_at=task.updated_at,
                idempotency_key=task.idempotency_key,
            )
            self._session.add(record)
        else:
            record.name = task.name
            record.payload = task.payload
            record.actor_id = task.actor_id
            record.status = task.status
            record.version = task.version
            record.created_at = task.created_at
            record.updated_at = task.updated_at
            record.idempotency_key = task.idempotency_key

        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def create_with_event(self, task: Task, event: TaskEvent) -> None:
        task_record = TaskRecord(
            id=task.id,
            trace_id=task.trace_id,
            name=task.name,
            payload=task.payload,
            actor_id=task.actor_id,
            status=task.status,
            version=task.version,
            created_at=task.created_at,
            updated_at=task.updated_at,
            idempotency_key=task.idempotency_key,
        )
        event_record = TaskEventRecord(
            id=event.id,
            task_id=event.task_id,
            from_status=event.from_status,
            to_status=event.to_status,
            version=event.version,
            created_at=event.created_at,
        )
        self._session.add(task_record)
        try:
            self._session.flush()
            self._session.add(event_record)
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            self._raise_idempotency_key_conflict_if_needed(task, exc)
            raise

    def create_with_event_and_outbox(
        self,
        task: Task,
        event: TaskEvent,
        outbox_message: TaskOutboxMessage,
    ) -> None:
        task_record = TaskRecord(
            id=task.id,
            trace_id=task.trace_id,
            name=task.name,
            payload=task.payload,
            actor_id=task.actor_id,
            status=task.status,
            version=task.version,
            created_at=task.created_at,
            updated_at=task.updated_at,
            idempotency_key=task.idempotency_key,
        )
        event_record = TaskEventRecord(
            id=event.id,
            task_id=event.task_id,
            from_status=event.from_status,
            to_status=event.to_status,
            version=event.version,
            created_at=event.created_at,
        )
        outbox_record = TaskOutboxRecord(
            id=outbox_message.id,
            task_id=outbox_message.task_id,
            event_type=outbox_message.event_type,
            payload=outbox_message.payload,
            attempts=outbox_message.attempts,
            available_at=outbox_message.available_at,
            published_at=outbox_message.published_at,
            failed_at=outbox_message.failed_at,
            last_error=outbox_message.last_error,
            created_at=outbox_message.created_at,
        )
        try:
            self._session.add(task_record)
            self._session.flush()
            self._session.add_all([event_record, outbox_record])
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            self._raise_idempotency_key_conflict_if_needed(task, exc)
            raise
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def save_outbox(self, message: TaskOutboxMessage) -> None:
        self._session.add(
            TaskOutboxRecord(
                id=message.id,
                task_id=message.task_id,
                event_type=message.event_type,
                payload=message.payload,
                attempts=message.attempts,
                available_at=message.available_at,
                published_at=message.published_at,
                failed_at=message.failed_at,
                last_error=message.last_error,
                created_at=message.created_at,
            )
        )
        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def list_unpublished_outbox(self) -> list[TaskOutboxMessage]:
        now = datetime.now(UTC).replace(tzinfo=None)
        statement = (
            select(TaskOutboxRecord)
            .where(TaskOutboxRecord.published_at.is_(None))
            .where(TaskOutboxRecord.failed_at.is_(None))
            .where(TaskOutboxRecord.available_at <= now)
            .order_by(TaskOutboxRecord.created_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
        records = self._session.scalars(statement).all()
        return [self._to_outbox_message(record) for record in records]

    def mark_outbox_published(
        self,
        message_id: UUID,
        published_at: datetime,
    ) -> None:
        record = self._session.get(TaskOutboxRecord, message_id)
        if record is None:
            raise KeyError(f"Outbox message {message_id} was not found")
        record.published_at = published_at
        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def mark_outbox_failed(
        self,
        message_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
        failed_at: datetime | None,
    ) -> None:
        statement = (
            update(TaskOutboxRecord)
            .where(TaskOutboxRecord.id == message_id)
            .where(TaskOutboxRecord.published_at.is_(None))
            .values(
                attempts=attempts,
                available_at=available_at,
                last_error=last_error,
                failed_at=failed_at,
            )
        )
        try:
            self._session.execute(statement)
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def _raise_idempotency_key_conflict_if_needed(
        self,
        task: Task,
        exc: IntegrityError,
    ) -> None:
        if task.idempotency_key is None:
            return

        raise IdempotencyKeyConflictError(task.idempotency_key) from exc

    def get(self, task_id: UUID) -> Task | None:
        # Task state can be changed by another API/Worker session (notably a
        # user cancellation). Always refresh instead of trusting this
        # Session's identity map during long-running execution.
        record = self._session.scalar(
            select(TaskRecord)
            .where(TaskRecord.id == task_id)
            .execution_options(populate_existing=True)
        )
        if record is None:
            return None

        return self._to_task(record)

    def get_by_idempotency_key(self, idempotency_key: str) -> Task | None:
        statement = select(TaskRecord).where(
            TaskRecord.idempotency_key == idempotency_key
        )
        record = self._session.scalar(statement)
        if record is None:
            return None

        return self._to_task(record)

    def list(
        self,
        status: TaskStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Task]:
        statement = (
            select(TaskRecord)
            .order_by(TaskRecord.created_at)
            .limit(limit)
            .offset(offset)
        )
        if status is not None:
            statement = statement.where(TaskRecord.status == status)

        records = self._session.scalars(statement).all()
        return [self._to_task(record) for record in records]

    def count(self, status: TaskStatus | None = None) -> int:
        statement = select(func.count()).select_from(TaskRecord)
        if status is not None:
            statement = statement.where(TaskRecord.status == status)
        return self._session.scalar(statement) or 0

    def transition_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
    ) -> bool:
        updated_at = datetime.now(UTC).replace(tzinfo=None)
        statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task_id)
            .where(TaskRecord.version == expected_version)
            .values(
                status=target_status,
                version=TaskRecord.version + 1,
                updated_at=updated_at,
            )
        )

        try:
            result = self._session.execute(statement)
            if result.rowcount == 1:
                self._session.add(
                    TaskEventRecord(
                        id=uuid4(),
                        task_id=task_id,
                        from_status=from_status,
                        to_status=target_status,
                        version=expected_version + 1,
                        created_at=updated_at,
                    )
                )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

        return result.rowcount == 1

    def transition_with_outbox_if_version_matches(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        target_status: TaskStatus,
        expected_version: int,
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        updated_at = datetime.now(UTC).replace(tzinfo=None)
        statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task_id)
            .where(TaskRecord.status == from_status)
            .where(TaskRecord.version == expected_version)
            .values(
                status=target_status,
                version=TaskRecord.version + 1,
                updated_at=updated_at,
            )
        )
        try:
            result = self._session.execute(statement)
            if result.rowcount == 1:
                self._session.add_all(
                    [
                        TaskEventRecord(
                            id=uuid4(),
                            task_id=task_id,
                            from_status=from_status,
                            to_status=target_status,
                            version=expected_version + 1,
                            created_at=updated_at,
                        ),
                        TaskOutboxRecord(
                            id=outbox_message.id,
                            task_id=outbox_message.task_id,
                            event_type=outbox_message.event_type,
                            payload=outbox_message.payload,
                            attempts=outbox_message.attempts,
                            available_at=outbox_message.available_at,
                            published_at=outbox_message.published_at,
                            failed_at=outbox_message.failed_at,
                            last_error=outbox_message.last_error,
                            created_at=outbox_message.created_at,
                        ),
                    ]
                )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return result.rowcount == 1

    def approve_and_queue_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        approval_payload: dict[str, object],
        outbox_message: TaskOutboxMessage,
    ) -> bool:
        updated_at = datetime.now(UTC).replace(tzinfo=None)
        try:
            record = self._session.get(TaskRecord, task_id)
            if (
                record is None
                or record.status != TaskStatus.WAITING_APPROVAL
                or record.version != expected_version
            ):
                return False
            record.status = TaskStatus.QUEUED
            record.version += 1
            record.updated_at = updated_at
            record.payload = {**record.payload, **approval_payload}
            self._session.add_all(
                [
                    TaskEventRecord(
                        id=uuid4(),
                        task_id=task_id,
                        from_status=TaskStatus.WAITING_APPROVAL,
                        to_status=TaskStatus.QUEUED,
                        version=record.version,
                        created_at=updated_at,
                    ),
                    TaskOutboxRecord(
                        id=outbox_message.id,
                        task_id=outbox_message.task_id,
                        event_type=outbox_message.event_type,
                        payload=outbox_message.payload,
                        attempts=outbox_message.attempts,
                        available_at=outbox_message.available_at,
                        published_at=outbox_message.published_at,
                        failed_at=outbox_message.failed_at,
                        last_error=outbox_message.last_error,
                        created_at=outbox_message.created_at,
                    ),
                ]
            )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return True

    def reject_approval_if_version_matches(
        self,
        task_id: UUID,
        expected_version: int,
        rejection_payload: dict[str, object],
    ) -> bool:
        updated_at = datetime.now(UTC).replace(tzinfo=None)
        try:
            record = self._session.get(TaskRecord, task_id)
            if (
                record is None
                or record.status != TaskStatus.WAITING_APPROVAL
                or record.version != expected_version
            ):
                return False
            record.status = TaskStatus.CANCELLED
            record.version += 1
            record.updated_at = updated_at
            record.payload = {**record.payload, **rejection_payload}
            self._session.add(
                TaskEventRecord(
                    id=uuid4(),
                    task_id=task_id,
                    from_status=TaskStatus.WAITING_APPROVAL,
                    to_status=TaskStatus.CANCELLED,
                    version=record.version,
                    created_at=updated_at,
                )
            )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return True

    def save_event(self, event: TaskEvent) -> None:
        record = TaskEventRecord(
            id=event.id,
            task_id=event.task_id,
            from_status=event.from_status,
            to_status=event.to_status,
            version=event.version,
            created_at=event.created_at,
        )
        self._session.add(record)
        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def list_events(self, task_id: UUID) -> list[TaskEvent]:
        statement = (
            select(TaskEventRecord)
            .where(TaskEventRecord.task_id == task_id)
            .order_by(TaskEventRecord.created_at)
        )
        records = self._session.scalars(statement).all()
        return [self._to_task_event(record) for record in records]

    def create_attempt(self, attempt: TaskAttempt) -> None:
        self._session.add(
            TaskAttemptRecord(
                id=attempt.id,
                task_id=attempt.task_id,
                attempt_number=attempt.attempt_number,
                status=attempt.status,
                lease_token=attempt.lease_token,
                started_at=attempt.started_at,
                heartbeat_at=attempt.heartbeat_at,
                finished_at=attempt.finished_at,
                last_error=attempt.last_error,
            )
        )
        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def list_attempts(self, task_id: UUID) -> list[TaskAttempt]:
        statement = (
            select(TaskAttemptRecord)
            .where(TaskAttemptRecord.task_id == task_id)
            .order_by(TaskAttemptRecord.attempt_number)
        )
        records = self._session.scalars(statement).all()
        return [self._to_task_attempt(record) for record in records]

    def claim_for_execution(
        self,
        task_id: UUID,
        from_status: TaskStatus,
        expected_version: int,
        lease_token: UUID,
        now: datetime,
    ) -> TaskExecutionClaim | None:
        statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task_id)
            .where(TaskRecord.status == from_status)
            .where(TaskRecord.version == expected_version)
            .values(
                status=TaskStatus.RUNNING,
                version=TaskRecord.version + 1,
                updated_at=now,
            )
        )
        try:
            result = self._session.execute(statement)
            if result.rowcount != 1:
                self._session.rollback()
                return None

            attempt_number = (
                self._session.scalar(
                    select(func.max(TaskAttemptRecord.attempt_number)).where(
                        TaskAttemptRecord.task_id == task_id
                    )
                )
                or 0
            ) + 1
            attempt = TaskAttempt(
                task_id=task_id,
                attempt_number=attempt_number,
                status=TaskAttemptStatus.RUNNING,
                lease_token=lease_token,
                started_at=now,
                heartbeat_at=now,
            )
            self._session.add_all(
                [
                    TaskEventRecord(
                        id=uuid4(),
                        task_id=task_id,
                        from_status=from_status,
                        to_status=TaskStatus.RUNNING,
                        version=expected_version + 1,
                        created_at=now,
                    ),
                    TaskAttemptRecord(
                        id=attempt.id,
                        task_id=attempt.task_id,
                        attempt_number=attempt.attempt_number,
                        status=attempt.status,
                        lease_token=attempt.lease_token,
                        started_at=attempt.started_at,
                        heartbeat_at=attempt.heartbeat_at,
                    ),
                ]
            )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

        record = self._session.get(TaskRecord, task_id)
        assert record is not None
        return TaskExecutionClaim(task=self._to_task(record), attempt=attempt)

    def finish_execution(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        finished_at: datetime,
        last_error: str | None = None,
        from_task_status: TaskStatus = TaskStatus.RUNNING,
    ) -> bool:
        task_statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task_id)
            .where(TaskRecord.status == from_task_status)
            .where(TaskRecord.version == expected_task_version)
            .values(
                status=target_task_status,
                version=TaskRecord.version + 1,
                updated_at=finished_at,
            )
        )
        attempt_statement = (
            update(TaskAttemptRecord)
            .where(TaskAttemptRecord.id == attempt_id)
            .where(TaskAttemptRecord.task_id == task_id)
            .where(TaskAttemptRecord.lease_token == lease_token)
            .where(TaskAttemptRecord.status == TaskAttemptStatus.RUNNING)
            .values(
                status=attempt_status,
                finished_at=finished_at,
                heartbeat_at=finished_at,
                last_error=last_error,
            )
        )
        try:
            task_result = self._session.execute(task_statement)
            attempt_result = self._session.execute(attempt_statement)
            if task_result.rowcount != 1 or attempt_result.rowcount != 1:
                self._session.rollback()
                return False
            self._session.add(
                TaskEventRecord(
                    id=uuid4(),
                    task_id=task_id,
                    from_status=from_task_status,
                    to_status=target_task_status,
                    version=expected_task_version + 1,
                    created_at=finished_at,
                )
            )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return True

    def finish_execution_with_result(
        self,
        task_id: UUID,
        expected_task_version: int,
        attempt_id: UUID,
        lease_token: UUID,
        attempt_status: TaskAttemptStatus,
        target_task_status: TaskStatus,
        result: TaskResult,
        finished_at: datetime,
    ) -> bool:
        task_statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task_id)
            .where(TaskRecord.status == TaskStatus.RUNNING)
            .where(TaskRecord.version == expected_task_version)
            .values(
                status=target_task_status,
                version=TaskRecord.version + 1,
                updated_at=finished_at,
            )
        )
        attempt_statement = (
            update(TaskAttemptRecord)
            .where(TaskAttemptRecord.id == attempt_id)
            .where(TaskAttemptRecord.task_id == task_id)
            .where(TaskAttemptRecord.lease_token == lease_token)
            .where(TaskAttemptRecord.status == TaskAttemptStatus.RUNNING)
            .values(
                status=attempt_status,
                finished_at=finished_at,
                heartbeat_at=finished_at,
            )
        )
        try:
            task_result = self._session.execute(task_statement)
            attempt_result = self._session.execute(attempt_statement)
            if task_result.rowcount != 1 or attempt_result.rowcount != 1:
                self._session.rollback()
                return False
            existing = self._session.scalar(
                select(TaskResultRecord).where(
                    TaskResultRecord.task_id == result.task_id
                )
            )
            if existing is None:
                self._session.add(
                    TaskResultRecord(
                        id=result.id,
                        task_id=result.task_id,
                        thread_id=result.thread_id,
                        final_answer=result.final_answer,
                        steps=result.steps,
                        trace=result.trace,
                        total_tokens=result.total_tokens,
                        approval_request=result.approval_request,
                        created_at=result.created_at,
                        updated_at=result.updated_at,
                    )
                )
            else:
                existing.thread_id = result.thread_id
                existing.final_answer = result.final_answer
                existing.steps = result.steps
                existing.trace = result.trace
                existing.total_tokens = result.total_tokens
                existing.approval_request = result.approval_request
                existing.updated_at = result.updated_at
            self._session.add(
                TaskEventRecord(
                    id=uuid4(),
                    task_id=task_id,
                    from_status=TaskStatus.RUNNING,
                    to_status=target_task_status,
                    version=expected_task_version + 1,
                    created_at=finished_at,
                )
            )
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return True

    def heartbeat_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        heartbeat_at: datetime,
    ) -> bool:
        statement = (
            update(TaskAttemptRecord)
            .where(TaskAttemptRecord.id == attempt_id)
            .where(TaskAttemptRecord.status == TaskAttemptStatus.RUNNING)
            .where(TaskAttemptRecord.lease_token == lease_token)
            .values(heartbeat_at=heartbeat_at)
        )
        try:
            result = self._session.execute(statement)
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return result.rowcount == 1

    def list_stale_attempts(
        self,
        stale_before: datetime,
        limit: int = 100,
    ) -> list[TaskAttempt]:
        statement = (
            select(TaskAttemptRecord)
            .where(TaskAttemptRecord.status == TaskAttemptStatus.RUNNING)
            .where(TaskAttemptRecord.heartbeat_at <= stale_before)
            .order_by(TaskAttemptRecord.heartbeat_at)
            .limit(limit)
        )
        records = self._session.scalars(statement).all()
        return [self._to_task_attempt(record) for record in records]

    def recover_stale_attempt(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        stale_before: datetime,
        max_attempts: int,
        recovered_at: datetime,
    ) -> TaskStatus | None:
        attempt = self._session.get(TaskAttemptRecord, attempt_id)
        if attempt is None:
            return None
        task = self._session.get(TaskRecord, attempt.task_id)
        if task is None:
            return None
        if task.status not in {
            TaskStatus.RUNNING,
            TaskStatus.CANCEL_REQUESTED,
        }:
            return None
        cancellation_requested = task.status is TaskStatus.CANCEL_REQUESTED
        target_status = (
            TaskStatus.CANCELLED
            if cancellation_requested
            else TaskStatus.RETRYING
            if attempt.attempt_number < max_attempts
            else TaskStatus.TIMEOUT
        )
        attempt_statement = (
            update(TaskAttemptRecord)
            .where(TaskAttemptRecord.id == attempt_id)
            .where(TaskAttemptRecord.status == TaskAttemptStatus.RUNNING)
            .where(TaskAttemptRecord.lease_token == lease_token)
            .where(TaskAttemptRecord.heartbeat_at <= stale_before)
            .values(
                status=(
                    TaskAttemptStatus.CANCELLED
                    if cancellation_requested
                    else TaskAttemptStatus.TIMED_OUT
                ),
                finished_at=recovered_at,
                last_error=(
                    "cancelled by user after worker lease expired"
                    if cancellation_requested
                    else "heartbeat expired"
                ),
            )
        )
        task_statement = (
            update(TaskRecord)
            .where(TaskRecord.id == task.id)
            .where(TaskRecord.status == task.status)
            .where(TaskRecord.version == task.version)
            .values(
                status=target_status,
                version=TaskRecord.version + 1,
                updated_at=recovered_at,
            )
        )
        try:
            attempt_result = self._session.execute(attempt_statement)
            task_result = self._session.execute(task_statement)
            if attempt_result.rowcount != 1 or task_result.rowcount != 1:
                self._session.rollback()
                return None
            records: list[object] = [
                TaskEventRecord(
                    id=uuid4(),
                    task_id=task.id,
                    from_status=task.status,
                    to_status=target_status,
                    version=task.version + 1,
                    created_at=recovered_at,
                )
            ]
            if target_status is TaskStatus.RETRYING:
                records.append(
                    TaskOutboxRecord(
                        id=uuid4(),
                        task_id=task.id,
                        event_type="task.execute",
                        payload=inject_current_trace_context(
                            {"task_id": str(task.id)}
                        ),
                        attempts=0,
                        available_at=recovered_at,
                        published_at=None,
                        failed_at=None,
                        last_error=None,
                        created_at=recovered_at,
                    )
                )
            self._session.add_all(records)
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise
        return target_status

    def save_result(self, result: TaskResult) -> None:
        record = self._session.get(TaskResultRecord, result.id)
        if record is None:
            record = self._session.scalar(
                select(TaskResultRecord).where(
                    TaskResultRecord.task_id == result.task_id
                )
            )
        if record is None:
            record = TaskResultRecord(id=result.id)
            self._session.add(record)
        record.task_id = result.task_id
        record.thread_id = result.thread_id
        record.final_answer = result.final_answer
        record.steps = result.steps
        record.trace = result.trace
        record.total_tokens = result.total_tokens
        record.approval_request = result.approval_request
        if record.created_at is None:
            record.created_at = result.created_at
        record.updated_at = result.updated_at
        try:
            self._session.commit()
        except SQLAlchemyError:
            self._session.rollback()
            raise

    def get_result(self, task_id: UUID) -> TaskResult | None:
        record = self._session.scalar(
            select(TaskResultRecord).where(TaskResultRecord.task_id == task_id)
        )
        if record is None:
            return None
        return self._to_task_result(record)

    def _to_task(self, record: TaskRecord) -> Task:
        return Task(
            id=record.id,
            trace_id=record.trace_id,
            name=record.name,
            payload=record.payload,
            actor_id=record.actor_id,
            status=record.status,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            idempotency_key=record.idempotency_key,
        )

    def _to_task_event(self, record: TaskEventRecord) -> TaskEvent:
        return TaskEvent(
            id=record.id,
            task_id=record.task_id,
            from_status=record.from_status,
            to_status=record.to_status,
            version=record.version,
            created_at=record.created_at,
        )

    def _to_task_attempt(self, record: TaskAttemptRecord) -> TaskAttempt:
        return TaskAttempt(
            id=record.id,
            task_id=record.task_id,
            attempt_number=record.attempt_number,
            status=record.status,
            lease_token=record.lease_token,
            started_at=record.started_at,
            heartbeat_at=record.heartbeat_at,
            finished_at=record.finished_at,
            last_error=record.last_error,
        )

    def _to_task_result(self, record: TaskResultRecord) -> TaskResult:
        return TaskResult(
            id=record.id,
            task_id=record.task_id,
            thread_id=record.thread_id,
            final_answer=record.final_answer,
            steps=record.steps,
            trace=record.trace,
            total_tokens=record.total_tokens,
            approval_request=record.approval_request,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    def _to_outbox_message(
        self,
        record: TaskOutboxRecord,
    ) -> TaskOutboxMessage:
        return TaskOutboxMessage(
            id=record.id,
            task_id=record.task_id,
            event_type=record.event_type,
            payload=record.payload,
            attempts=record.attempts,
            available_at=record.available_at,
            published_at=record.published_at,
            failed_at=record.failed_at,
            last_error=record.last_error,
            created_at=record.created_at,
        )
