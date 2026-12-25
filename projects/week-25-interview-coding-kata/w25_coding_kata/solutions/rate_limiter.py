"""Low-level design: a token bucket per tenant in front of a model."""

import threading
from collections.abc import Callable, Hashable


class RateLimiter:
    """Each key may burst up to `burst` requests and refills at `rate` per second.

    Refill is worked out when a request arrives, so idle keys need no background timer.
    """

    def __init__(self, rate: float, burst: int, clock: Callable[[], float]) -> None:
        if rate <= 0 or burst < 1:
            raise ValueError("rate and burst must be positive")
        self._rate, self._burst, self._clock = rate, burst, clock
        self._buckets: dict[Hashable, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: Hashable) -> bool:
        with self._lock:  # reading the level and lowering it must be one step
            now = self._clock()
            level, since = self._buckets.get(key, (float(self._burst), now))
            level = min(float(self._burst), level + (now - since) * self._rate)
            allowed = level >= 1
            self._buckets[key] = (level - 1 if allowed else level, now)
            return allowed
