"""Wrong on purpose: resets a counter, so a burst at each side of the reset gets through."""

import threading
from collections.abc import Callable, Hashable


class RateLimiter:
    def __init__(self, rate: float, burst: int, clock: Callable[[], float]) -> None:
        self.window, self.burst, self.clock = burst / rate, burst, clock
        self.counts: dict[tuple[Hashable, int], int] = {}
        self.lock = threading.Lock()

    def allow(self, key: Hashable) -> bool:
        with self.lock:
            slot = (key, int(self.clock() / self.window))
            self.counts[slot] = self.counts.get(slot, 0) + 1
            return self.counts[slot] <= self.burst
