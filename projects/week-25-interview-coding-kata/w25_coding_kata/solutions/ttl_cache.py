"""Low-level design: an answer cache with a size limit and an age limit."""

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable


class TTLCache:
    """Least recently used, with expiry. All operations are O(1), amortised.

    Every entry lives equally long, so the order of writing is also the order of expiry.
    Two ordered dicts, one by use and one by write, avoid scanning for old entries.
    """

    def __init__(self, capacity: int, ttl: float, clock: Callable[[], float]) -> None:
        if capacity < 1 or ttl <= 0:
            raise ValueError("capacity and ttl must be positive")
        self._capacity, self._ttl, self._clock = capacity, ttl, clock
        self._by_use: OrderedDict[Hashable, object] = OrderedDict()
        self._written: OrderedDict[Hashable, float] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> object | None:
        with self._lock:
            self._drop_expired()
            if key not in self._by_use:
                return None
            self._by_use.move_to_end(key)
            return self._by_use[key]

    def put(self, key: Hashable, value: object) -> None:
        with self._lock:
            self._drop_expired()  # first, so a dead entry never pushes out a live one
            if key not in self._by_use and len(self._by_use) == self._capacity:
                oldest, _ = self._by_use.popitem(last=False)
                del self._written[oldest]
            self._by_use[key] = value
            self._by_use.move_to_end(key)
            self._written[key] = self._clock()
            self._written.move_to_end(key)

    def __len__(self) -> int:
        with self._lock:
            return len(self._by_use)

    def _drop_expired(self) -> None:
        now = self._clock()
        while self._written:
            key, written = next(iter(self._written.items()))
            if now - written < self._ttl:
                return
            del self._written[key], self._by_use[key]
