from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hashlib
from typing import AsyncContextManager, Protocol

from psycopg_pool import AsyncConnectionPool


class ThreadLockUnavailableError(Exception):
    def __init__(self, thread_id: str) -> None:
        self.thread_id = thread_id
        super().__init__(f"Agent thread is already executing: {thread_id}")


class ThreadExecutionLock(Protocol):
    def hold(self, thread_id: str) -> AsyncContextManager[None]: ...


class NoopThreadExecutionLock:
    @asynccontextmanager
    async def hold(self, _thread_id: str) -> AsyncIterator[None]:
        yield


class PostgresAdvisoryThreadExecutionLock:
    """Coordinate one Agent thread across processes using PostgreSQL."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    @asynccontextmanager
    async def hold(self, thread_id: str) -> AsyncIterator[None]:
        lock_key = _thread_lock_key(thread_id)
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                "SELECT pg_try_advisory_lock(%s) AS acquired",
                (lock_key,),
            )
            row = await cursor.fetchone()
            if row is None or not row["acquired"]:
                raise ThreadLockUnavailableError(thread_id)
            try:
                yield
            finally:
                await connection.execute(
                    "SELECT pg_advisory_unlock(%s)",
                    (lock_key,),
                )


def _thread_lock_key(thread_id: str) -> int:
    if thread_id == "":
        raise ValueError("thread_id must not be empty")
    digest = hashlib.sha256(thread_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


__all__ = [
    "NoopThreadExecutionLock",
    "PostgresAdvisoryThreadExecutionLock",
    "ThreadExecutionLock",
    "ThreadLockUnavailableError",
]
