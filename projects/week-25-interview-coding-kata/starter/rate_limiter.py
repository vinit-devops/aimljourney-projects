"""Low-level design: a token bucket per tenant in front of a model."""

from collections.abc import Callable, Hashable


class RateLimiter:
    """Token bucket per key: starts full with `burst` tokens, refills at `rate` per second.

    allow takes one token if there is one. A refused request costs nothing. Keys don't affect
    each other. Safe to call from many threads.
    """

    def __init__(self, rate: float, burst: int, clock: Callable[[], float]) -> None:
        raise NotImplementedError

    def allow(self, key: Hashable) -> bool:
        raise NotImplementedError
