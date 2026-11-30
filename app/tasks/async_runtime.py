import asyncio
from collections.abc import Coroutine
from concurrent.futures import Future
from threading import Event, Lock, Thread
from typing import Any, TypeVar


Result = TypeVar("Result")


class AsyncioThreadRunner:
    """Own one event loop for process-lifetime asynchronous resources."""

    def __init__(self) -> None:
        self._ready = Event()
        self._closed = False
        self._close_lock = Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread = Thread(
            target=self._serve,
            name="agent-async-runtime",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait()

    def run(self, coroutine: Coroutine[Any, Any, Result]) -> Result:
        if self._closed or self._loop is None:
            coroutine.close()
            raise RuntimeError("async runtime is closed")
        future: Future[Result] = asyncio.run_coroutine_threadsafe(
            coroutine,
            self._loop,
        )
        return future.result()

    def close(self) -> None:
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
            if loop is not None:
                loop.call_soon_threadsafe(loop.stop)
            self._thread.join()

    def _serve(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            loop.close()
            self._loop = None


__all__ = ["AsyncioThreadRunner"]
