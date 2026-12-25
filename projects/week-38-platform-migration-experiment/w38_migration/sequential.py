"""A confidence interval that stays valid however often you look at it.

An ordinary 95% interval is right for one look at a time fixed in advance. Look every day and stop
at the first "significant" result, and you will be wrong far more often than 5% of the time. The
interval here (Robbins' normal mixture) is wider and holds for all looks together.
It relies on a large-sample approximation, so don't decide on the first few dozen tickets.
"""

from dataclasses import dataclass
from math import log, sqrt

import numpy as np


def radius(variance_sum: float, count: int, alpha: float = 0.05, rho: float = 200.0) -> float:
    """Half the width after `count` observations. `rho` sets where the interval is tightest."""
    spread = variance_sum + rho
    return sqrt(spread * log(spread / (rho * alpha**2))) / count


@dataclass
class Difference:
    """Running estimate of (new rate - old rate) for an outcome that is 0 or 1."""

    expected: float  # A guess made beforehand. It narrows the interval and can't bias it.
    count: int = 0
    total: float = 0.0
    squares: float = 0.0

    def add(self, in_new: bool, outcome: bool, share: float) -> None:
        """`share` is the chance this ticket had of going to the new version at that moment."""
        weight = 1 / share if in_new else -1 / (1 - share)
        value = weight * (outcome - self.expected)
        self.count += 1
        self.total += value
        self.squares += value**2

    @property
    def mean(self) -> float:
        return self.total / self.count if self.count else 0.0

    def interval(self) -> tuple[float, float]:
        if not self.count:
            return -1.0, 1.0
        # Weights of 20 at a 5% share make the raw sums large. Scale them to unit size first.
        scale = sqrt(max(self.squares / self.count, 1e-12))
        width = scale * radius(self.count, self.count)
        return max(-1.0, self.mean - width), min(1.0, self.mean + width)


@dataclass(frozen=True)
class Peeking:
    looks: int
    fixed: float
    sequential: float


def false_alarms(looks: int, step: int, runs: int, rate: float, seed: int) -> Peeking:
    """Compare a version with itself. Every "significant" difference is a false alarm."""
    rng = np.random.default_rng(seed)
    size = looks * step
    outcome = rng.random((runs, size)) < rate
    value = np.where(rng.random((runs, size)) < 0.5, 2.0, -2.0) * (outcome - rate)
    ends = np.arange(step, size + 1, step)
    total = np.abs(value.cumsum(axis=1)[:, ends - 1])
    scale = np.sqrt((value**2).cumsum(axis=1)[:, ends - 1] / ends)
    fixed = total / ends > 1.96 * scale / np.sqrt(ends)
    safe = total / ends > scale * np.array([radius(int(n), int(n)) for n in ends])
    return Peeking(looks, float(fixed.any(axis=1).mean()), float(safe.any(axis=1).mean()))
