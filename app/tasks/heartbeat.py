import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol
from uuid import UUID

from app.tasks.service import TaskService


class AttemptHeartbeater(Protocol):
    async def heartbeat(self, attempt_id: UUID, lease_token: UUID) -> bool: ...


TaskServiceFactory = Callable[[], AbstractContextManager[TaskService]]


class ThreadedTaskServiceHeartbeater:
    """Writes heartbeats with a fresh synchronous TaskService in a worker thread."""

    def __init__(self, task_service_factory: TaskServiceFactory) -> None:
        self._task_service_factory = task_service_factory

    async def heartbeat(self, attempt_id: UUID, lease_token: UUID) -> bool:
        return await asyncio.to_thread(
            self._heartbeat_sync,
            attempt_id,
            lease_token,
        )

    def _heartbeat_sync(self, attempt_id: UUID, lease_token: UUID) -> bool:
        with self._task_service_factory() as task_service:
            return task_service.heartbeat_attempt(attempt_id, lease_token)


class TaskHeartbeatRunner:
    def __init__(
        self,
        heartbeater: AttemptHeartbeater,
        interval_seconds: float = 30.0,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self._heartbeater = heartbeater
        self._interval_seconds = interval_seconds

    async def run(
        self,
        attempt_id: UUID,
        lease_token: UUID,
        stop_event: asyncio.Event,
    ) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self._interval_seconds,
                )
                return
            except TimeoutError:
                pass

            still_owned = await self._heartbeater.heartbeat(
                attempt_id,
                lease_token,
            )
            if not still_owned:
                return
