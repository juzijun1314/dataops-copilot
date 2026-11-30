import asyncio

import pytest

from app.tasks.async_runtime import AsyncioThreadRunner


def test_runner_reuses_one_event_loop_across_calls() -> None:
    runner = AsyncioThreadRunner()
    try:
        first_loop = runner.run(_running_loop_id())
        second_loop = runner.run(_running_loop_id())
    finally:
        runner.close()

    assert first_loop == second_loop


def test_runner_rejects_work_after_close() -> None:
    runner = AsyncioThreadRunner()
    runner.close()

    with pytest.raises(RuntimeError, match="closed"):
        runner.run(_running_loop_id())


async def _running_loop_id() -> int:
    await asyncio.sleep(0)
    return id(asyncio.get_running_loop())
