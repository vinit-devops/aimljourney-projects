"""An async streaming client that bounds everything: time, memory and open connections."""

import asyncio
import contextlib
import json
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import cast

import httpx


class ModelError(Exception):
    """Base class. `retryable` tells the caller whether the same request could succeed later."""

    retryable = False


class RequestRefused(ModelError):
    """The server says the request itself is wrong."""


class Overloaded(ModelError):
    retryable = True


class TooManyWaiting(ModelError):
    """This client is full. It refuses at once instead of building a hidden queue."""

    retryable = True


class FirstTokenTimeout(ModelError):
    retryable = True


class StreamStalled(ModelError):
    """Text started and then stopped. A retry repeats text the user may already have seen."""


class StreamBroken(ModelError):
    """The stream ended without its final event, or contained something unreadable."""


class DeadlineExceeded(ModelError):
    pass


@dataclass(frozen=True)
class Limits:
    first_token_seconds: float = 2.0
    idle_seconds: float = 2.0
    total_seconds: float = 30.0
    buffer: int = 8  # Text pieces held for a slow reader.
    concurrent: int = 4  # Open connections.
    waiting: int = 8  # Callers allowed to queue for a connection.

    def __post_init__(self) -> None:
        if self.buffer < 1 or self.concurrent < 1:
            # asyncio.Queue(0) means "no limit", the opposite of what 0 suggests.
            raise ValueError("buffer and concurrent must be at least 1")


@dataclass
class Stream:
    """Iterate over it to get text. It raises a ModelError if the reply does not finish."""

    queue: asyncio.Queue[str | ModelError | None]
    peak_buffered: int = 0
    finished: bool = False
    error: ModelError | None = None

    def __aiter__(self) -> "Stream":
        return self

    async def __anext__(self) -> str:
        if self.error:
            raise self.error
        if self.finished:
            raise StopAsyncIteration
        item = await self.queue.get()
        if isinstance(item, ModelError):
            self.error = item
            raise item
        if item is None:
            self.finished = True
            raise StopAsyncIteration
        return item


async def surviving_tasks(before: set[asyncio.Task[None]]) -> set[asyncio.Task[None]]:
    """Tasks started since `before` that are still alive once pending cleanup has had its turn.

    httpx nests several generators, and asyncio closes the inner ones in short tasks of its own.
    Those end within a few loop turns. A leaked reader does not.
    """
    turns = 0
    while (extra := asyncio.all_tasks() - before) and turns < 100:
        await asyncio.sleep(0)
        turns += 1
    return extra


class ModelClient:
    def __init__(self, http: httpx.AsyncClient, limits: Limits | None = None) -> None:
        self.http = http
        self.limits = limits or Limits()
        self.connections = asyncio.Semaphore(self.limits.concurrent)
        self.waiting = 0

    @contextlib.asynccontextmanager
    async def stream(self, path: str) -> AsyncIterator[Stream]:
        """Open a reply. Leaving the block, for any reason, closes the connection."""
        if self.connections.locked() and self.waiting >= self.limits.waiting:
            raise TooManyWaiting(f"{self.waiting} callers are already waiting")
        deadline = asyncio.timeout(self.limits.total_seconds)
        try:
            async with deadline:  # Waiting for a connection spends the caller's time too.
                self.waiting += 1
                try:
                    await self.connections.acquire()
                finally:
                    self.waiting -= 1
                try:
                    async with self._reading(path) as stream:
                        yield stream
                finally:
                    self.connections.release()
        except TimeoutError as exc:
            if deadline.expired():
                raise DeadlineExceeded(f"no result in {self.limits.total_seconds:g} s") from exc
            raise  # The caller's own timeout inside the block is not ours to rename.

    @contextlib.asynccontextmanager
    async def _reading(self, path: str) -> AsyncIterator[Stream]:
        """Own the background reader: it never outlives this block."""
        stream = Stream(asyncio.Queue(self.limits.buffer))
        reader = asyncio.create_task(self._read(path, stream))
        try:
            yield stream
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def _read(self, path: str, stream: Stream) -> None:
        result: ModelError | None = None
        try:
            await self._copy_events(path, stream)
        except ModelError as exc:
            result = exc
        except httpx.HTTPError as exc:
            result = StreamBroken(f"connection failed: {type(exc).__name__}")
        await stream.queue.put(result)

    async def _copy_events(self, path: str, stream: Stream) -> None:
        started = False
        # Each phase has its own timer, so httpx's general timeout is switched off.
        opened = self.http.stream("GET", path, timeout=None)
        async with contextlib.AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(self.limits.first_token_seconds) as timer:
                    response = await stack.enter_async_context(opened)
                    if response.status_code in (429, 503):
                        raise Overloaded(f"server answered {response.status_code}")
                    if response.status_code != 200:
                        raise RequestRefused(f"server answered {response.status_code}")
                    # A generator dropped halfway is closed later by a stray task. Close it here.
                    lines = cast("AsyncGenerator[str]", response.aiter_lines())
                    await stack.enter_async_context(contextlib.aclosing(lines))
                    async for line in lines:
                        if not line.startswith("data: "):
                            continue
                        event = self._parse(line)
                        if event["type"] == "done":
                            return
                        if event["type"] == "error":
                            raise StreamBroken(f"server error: {event.get('message')}")
                        started = True
                        # Stop the timer while a slow reader makes us wait: that is not a stall.
                        timer.reschedule(None)
                        await stream.queue.put(str(event["text"]))
                        stream.peak_buffered = max(stream.peak_buffered, stream.queue.qsize())
                        timer.reschedule(
                            asyncio.get_running_loop().time() + self.limits.idle_seconds
                        )
            except TimeoutError as exc:
                if started:
                    raise StreamStalled(f"silent for {self.limits.idle_seconds:g} s") from exc
                limit = self.limits.first_token_seconds
                raise FirstTokenTimeout(f"nothing arrived in {limit:g} s") from exc
        raise StreamBroken("stream ended without a final event")

    @staticmethod
    def _parse(line: str) -> dict[str, object]:
        try:
            event = json.loads(line.removeprefix("data: "))
            if event["type"] == "delta" and not isinstance(event["text"], str):
                raise TypeError("text is not a string")
        except (ValueError, KeyError, TypeError) as exc:
            raise StreamBroken("unreadable event") from exc
        if event["type"] not in ("delta", "done", "error"):
            raise StreamBroken(f"unknown event type {event['type']!r}")
        return event
