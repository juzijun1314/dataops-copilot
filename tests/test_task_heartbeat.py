import asyncio
from uuid import UUID, uuid4

from app.tasks.heartbeat import TaskHeartbeatRunner


class RecordingHeartbeater:
    def __init__(self, results: list[bool] | None = None) -> None:
        self.calls: list[tuple[UUID, UUID]] = []
        self._results = iter(results or [])

    async def heartbeat(self, attempt_id: UUID, lease_token: UUID) -> bool:
        self.calls.append((attempt_id, lease_token))
        return next(self._results, True)


def test_runner_sends_heartbeats_until_stopped() -> None:
    async def scenario() -> None:
        heartbeater = RecordingHeartbeater()
        runner = TaskHeartbeatRunner(heartbeater, interval_seconds=0.001)
        attempt_id = uuid4()
        lease_token = uuid4()
        stop_event = asyncio.Event()

        task = asyncio.create_task(
            runner.run(attempt_id, lease_token, stop_event)
        )
        while len(heartbeater.calls) < 2:
            await asyncio.sleep(0.001)
        stop_event.set()
        await task

        assert heartbeater.calls[:2] == [
            (attempt_id, lease_token),
            (attempt_id, lease_token),
        ]

    asyncio.run(scenario())


def test_runner_stops_when_lease_is_no_longer_owned() -> None:
    async def scenario() -> None:
        heartbeater = RecordingHeartbeater(results=[False])
        runner = TaskHeartbeatRunner(heartbeater, interval_seconds=0.001)

        await runner.run(uuid4(), uuid4(), asyncio.Event())

        assert len(heartbeater.calls) == 1

    asyncio.run(scenario())


def test_runner_can_stop_before_first_heartbeat() -> None:
    async def scenario() -> None:
        heartbeater = RecordingHeartbeater()
        runner = TaskHeartbeatRunner(heartbeater, interval_seconds=60)
        stop_event = asyncio.Event()
        stop_event.set()

        await runner.run(uuid4(), uuid4(), stop_event)

        assert heartbeater.calls == []

    asyncio.run(scenario())
