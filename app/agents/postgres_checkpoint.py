from collections.abc import Coroutine
from typing import Any, TypeVar

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.tasks.async_runtime import AsyncioThreadRunner
from app.agents.thread_lock import PostgresAdvisoryThreadExecutionLock


Result = TypeVar("Result")


class PostgresCheckpointRuntime:
    """Own the event loop, pool, and LangGraph PostgreSQL checkpointer."""

    def __init__(
        self,
        database_url: str,
        *,
        min_pool_size: int = 1,
        max_pool_size: int = 5,
    ) -> None:
        if min_pool_size < 1:
            raise ValueError("min_pool_size must be at least 1")
        if max_pool_size < min_pool_size:
            raise ValueError("max_pool_size must be at least min_pool_size")
        self._runner = AsyncioThreadRunner()
        self._closed = False
        try:
            (
                self._pool,
                self._lock_pool,
                self.checkpointer,
                self.store,
            ) = self._runner.run(
                self._open(
                    _to_psycopg_url(database_url),
                    min_pool_size,
                    max_pool_size,
                )
            )
            self.thread_lock = PostgresAdvisoryThreadExecutionLock(self._lock_pool)
        except BaseException:
            self._runner.close()
            raise

    def run(self, coroutine: Coroutine[Any, Any, Result]) -> Result:
        return self._runner.run(coroutine)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._runner.run(self._close_pools())
        self._runner.close()

    async def _close_pools(self) -> None:
        await self._lock_pool.close()
        await self._pool.close()

    @staticmethod
    async def _open(
        conninfo: str,
        min_pool_size: int,
        max_pool_size: int,
    ) -> tuple[
        AsyncConnectionPool,
        AsyncConnectionPool,
        AsyncPostgresSaver,
        AsyncPostgresStore,
    ]:
        pool = AsyncConnectionPool(
            conninfo=conninfo,
            min_size=min_pool_size,
            max_size=max_pool_size,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        )
        await pool.open(wait=True)
        lock_pool = AsyncConnectionPool(
            conninfo=conninfo,
            min_size=0,
            max_size=max_pool_size,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        )
        try:
            await lock_pool.open(wait=True)
            checkpointer = AsyncPostgresSaver(pool)
            await checkpointer.setup()
            store = AsyncPostgresStore(pool)
            await store.setup()
        except BaseException:
            await lock_pool.close()
            await pool.close()
            raise
        return pool, lock_pool, checkpointer, store


def _to_psycopg_url(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url.removeprefix(
            "postgresql+psycopg://"
        )
    if database_url.startswith(("postgresql://", "postgres://")):
        return database_url
    raise ValueError("PostgreSQL checkpointing requires a PostgreSQL database URL")


__all__ = ["PostgresCheckpointRuntime"]
