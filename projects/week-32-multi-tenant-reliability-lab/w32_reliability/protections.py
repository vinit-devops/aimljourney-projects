"""The protective parts. None of them knows it is being run on a virtual clock."""

import asyncio
import heapq
from collections import Counter, defaultdict, deque
from typing import Protocol

from .virtual import now


class Unavailable(Exception):
    """The call was refused or failed. `retry` says whether another try could help."""

    def __init__(self, reason: str, retry: bool = True) -> None:
        super().__init__(reason)
        self.reason, self.retry = reason, retry


class RetryBudget:
    """Allow about one retry for every ten first tries, whoever asks.

    A per-call limit of three tries still triples the load when everything fails. A shared
    budget can't, because failures don't refill it.
    """

    def __init__(self, ratio: float = 0.1, most: float = 10) -> None:
        self.ratio, self.most, self.tokens = ratio, most, most

    def success(self) -> None:
        self.tokens = min(self.most, self.tokens + self.ratio)

    def spend(self) -> bool:
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Breaker:
    """Stop calling something that keeps failing, then let single probes find out if it's back.

    Simplified: a slow answer from before the breaker opened can be taken for the probe's.
    """

    def __init__(self, window: int = 20, share: float = 0.5, rest: float = 3.0) -> None:
        self.results: deque[bool] = deque(maxlen=window)
        self.share, self.rest = share, rest
        self.open_until: float | None = None
        self.probing = False

    def allow(self) -> bool:
        if self.open_until is None:
            return True
        if now() < self.open_until or self.probing:
            return False
        self.probing = True
        return True

    def record(self, ok: bool) -> None:
        if self.probing:
            self.probing = False
            self.open_until = None if ok else now() + self.rest
            self.results.clear()
            return
        self.results.append(ok)
        full = len(self.results) == self.results.maxlen
        if (
            self.open_until is None
            and full
            and self.results.count(False) >= self.share * len(self.results)
        ):
            self.open_until = now() + self.rest


class Bulkhead:
    """At most `limit` calls per tenant inside one dependency, waiting or running."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.inside: Counter[str] = Counter()

    def enter(self, tenant: str) -> bool:
        if self.inside[tenant] >= self.limit:
            return False
        self.inside[tenant] += 1
        return True

    def leave(self, tenant: str) -> None:
        self.inside[tenant] -= 1


class WaitingLine[T](Protocol):
    def put(self, tenant: str, item: T) -> None: ...
    async def get(self) -> T: ...


class Fifo[T]:
    def __init__(self) -> None:
        self._items: deque[T] = deque()
        self._ready = asyncio.Semaphore(0)

    def put(self, tenant: str, item: T) -> None:
        self._items.append(item)
        self._ready.release()

    async def get(self) -> T:
        await self._ready.acquire()
        return self._items.popleft()


class WeightedFair[T]:
    """Weighted fair queueing. Each item gets a finish tag, and the lowest tag goes first.

    A busy tenant's tags run ahead, so a quiet tenant's next item slips in front. Starting from
    the current tag means nobody saves up credit while idle.
    """

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        self._weights = weights or {}
        self._heap: list[tuple[float, int, T]] = []
        self._last: dict[str, float] = defaultdict(float)
        self._clock, self._count = 0.0, 0
        self._ready = asyncio.Semaphore(0)

    def put(self, tenant: str, item: T) -> None:
        tag = max(self._clock, self._last[tenant]) + 1 / self._weights.get(tenant, 1.0)
        self._last[tenant] = tag
        self._count += 1
        heapq.heappush(self._heap, (tag, self._count, item))
        self._ready.release()

    async def get(self) -> T:
        await self._ready.acquire()
        self._clock, _, item = heapq.heappop(self._heap)
        return item
