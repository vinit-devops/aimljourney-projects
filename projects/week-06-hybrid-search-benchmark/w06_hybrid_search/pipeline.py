"""Embed many texts through a service that limits both parallel calls and calls per second."""

import asyncio
import contextlib
import selectors
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .dense import Matrix


class RateLimited(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"retry after {retry_after:g} s")
        self.retry_after = retry_after


@dataclass
class EmbeddingService:
    """A scripted remote service. The vectors are real and its delays and limits are simulated."""

    embed: Callable[[Sequence[str]], Matrix]
    per_second: int = 5
    parallel: int = 3
    seconds: float = 0.5
    recent: deque[float] = field(default_factory=deque)
    active: int = 0
    accepted: int = 0
    refused: int = 0

    async def __call__(self, texts: Sequence[str]) -> Matrix:
        now = asyncio.get_running_loop().time()
        while self.recent and self.recent[0] <= now - 1 + 1e-9:
            self.recent.popleft()
        if self.active >= self.parallel or len(self.recent) >= self.per_second:
            self.refused += 1
            raise RateLimited(0.5)
        self.recent.append(now)
        self.accepted += 1
        self.active += 1
        try:
            await asyncio.sleep(self.seconds)
            return self.embed(texts)
        finally:
            self.active -= 1


class Pacer:
    """Hand out one start time every 1/rate seconds. Waiting callers keep their order."""

    def __init__(self, per_second: float) -> None:
        if per_second <= 0:
            raise ValueError("rate must be positive")
        self.gap = 1 / per_second
        self.next_start = 0.0

    async def wait(self) -> None:
        now = asyncio.get_running_loop().time()
        start = max(now, self.next_start)
        self.next_start = start + self.gap  # Booked before the await, so nobody shares a slot.
        await asyncio.sleep(start - now)


async def embed_all(
    texts: Sequence[str],
    service: Callable[[Sequence[str]], Awaitable[Matrix]],
    batch: int = 8,
    parallel: int = 3,
    per_second: float = 5,
    attempts: int = 4,
) -> Matrix:
    """Return one vector per text, in the original order, or raise. It never drops a batch."""
    slots, pacer = asyncio.Semaphore(parallel), Pacer(per_second)

    async def one(part: Sequence[str]) -> Matrix:
        for attempt in range(1, attempts + 1):
            async with slots:
                await pacer.wait()
                with contextlib.suppress(RateLimited):
                    return await service(part)
            # The slot is free again while this batch waits its turn to retry.
            if attempt < attempts:
                await asyncio.sleep(0.5 * 2 ** (attempt - 1))
        raise RuntimeError(f"a batch was refused {attempts} times")

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(one(texts[i : i + batch])) for i in range(0, len(texts), batch)
            ]
    except* RuntimeError as errors:
        raise RuntimeError(str(errors.exceptions[0])) from errors
    return np.concatenate([t.result() for t in tasks])


class _SkippingSelector(selectors.DefaultSelector):
    """When every task is asleep, jump to the next wake-up time instead of waiting for it."""

    now = 0.0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        self.now += timeout or 0
        return super().select(0)


def run_simulated[T](work: Coroutine[Any, Any, T]) -> tuple[T, float]:
    """Run real asyncio code on a clock that skips idle time. Returns the result and its seconds."""
    selector = _SkippingSelector()
    loop = asyncio.SelectorEventLoop(selector)
    loop.time = lambda: selector.now
    try:
        return loop.run_until_complete(work), selector.now
    finally:
        loop.close()
