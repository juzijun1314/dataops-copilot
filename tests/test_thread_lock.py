import os
from uuid import uuid4

import pytest

from app.agents.postgres_checkpoint import PostgresCheckpointRuntime
from app.agents.thread_lock import ThreadLockUnavailableError, _thread_lock_key


def test_thread_lock_key_is_stable_and_thread_specific() -> None:
    assert _thread_lock_key("session-1") == _thread_lock_key("session-1")
    assert _thread_lock_key("session-1") != _thread_lock_key("session-2")


def test_thread_lock_key_rejects_empty_thread_id() -> None:
    with pytest.raises(ValueError, match="thread_id must not be empty"):
        _thread_lock_key("")


@pytest.mark.skipif(
    "TEST_POSTGRES_URL" not in os.environ,
    reason="TEST_POSTGRES_URL is required for PostgreSQL integration",
)
def test_postgres_thread_lock_is_exclusive_and_released() -> None:
    runtime = PostgresCheckpointRuntime(os.environ["TEST_POSTGRES_URL"])
    thread_id = f"thread-lock-{uuid4()}"

    async def verify() -> None:
        async with runtime.thread_lock.hold(thread_id):
            with pytest.raises(ThreadLockUnavailableError):
                async with runtime.thread_lock.hold(thread_id):
                    pass
        async with runtime.thread_lock.hold(thread_id):
            pass

    try:
        runtime.run(verify())
    finally:
        runtime.close()
