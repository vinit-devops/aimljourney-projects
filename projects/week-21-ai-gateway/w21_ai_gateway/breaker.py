"""A circuit breaker: stop calling a path that keeps failing, then test it with one request."""

from collections.abc import Callable
from typing import Literal

Clock = Callable[[], float]


class Breaker:
    def __init__(self, clock: Clock, threshold: int = 3, cooldown: float = 30.0) -> None:
        self._clock = clock
        self._threshold = threshold
        self._cooldown = cooldown
        self._failures = 0
        self._opened_at: float | None = None
        self._probing = False

    @property
    def state(self) -> Literal["closed", "open", "half-open"]:
        if self._opened_at is None:
            return "closed"
        waited = self._clock() - self._opened_at
        return "half-open" if waited >= self._cooldown else "open"

    def allow(self) -> bool:
        if self.state == "closed":
            return True
        if self.state == "open" or self._probing:
            return False
        self._probing = True  # one test request, not the whole crowd at once
        return True

    def success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self._probing = False

    def failure(self) -> None:
        self._failures += 1
        if self._probing or self._failures >= self._threshold:
            self._opened_at = self._clock()
        self._probing = False

    def abandon(self) -> None:
        """The caller left before we learned anything. Let somebody else be the test."""
        self._probing = False
