"""Capacity arithmetic: Little's law, utilisation, and Erlang C for the wait.

Erlang C assumes random (Poisson) arrivals, exponentially spread job times, identical workers and
an unlimited queue. Real job times are often more lopsided, which makes real waits longer.
"""

import math
from dataclasses import dataclass

from .contracts import Plan, Resource


def in_progress(arrivals_per_second: float, seconds: float) -> float:
    """Little's law: how many are inside at once, on average."""
    return arrivals_per_second * seconds


def utilisation(rate: float, job_seconds: float, workers: int) -> float:
    return in_progress(rate, job_seconds) / workers


def chance_of_waiting(rate: float, job_seconds: float, workers: int) -> float:
    """Erlang C, through the Erlang B recursion, which stays stable for large worker counts."""
    load = in_progress(rate, job_seconds)
    if load >= workers:
        return 1.0
    blocked = 1.0
    for n in range(1, workers + 1):
        blocked = load * blocked / (n + load * blocked)
    return blocked / (1 - (load / workers) * (1 - blocked))


def wait_percentile(rate: float, job_seconds: float, workers: int, fraction: float = 0.95) -> float:
    """Seconds in the queue. Infinite once arrivals reach what the workers can finish."""
    spare = workers / job_seconds - rate
    if spare <= 0:
        return math.inf
    chance = chance_of_waiting(rate, job_seconds, workers)
    return max(0.0, math.log(chance / (1 - fraction)) / spare)


@dataclass(frozen=True)
class Thresholds:
    slow_rate: float  # above this, p95 wait misses its target although nothing is refused
    full_rate: float  # above this, the queue only grows and refusals follow


def thresholds(plan: Plan) -> Thresholds:
    full = plan.workers / plan.job_seconds
    low, high = 0.0, full
    for _ in range(50):  # wait rises with rate, so bisection finds the crossing
        middle = (low + high) / 2
        wait = wait_percentile(middle, plan.job_seconds, plan.workers)
        low, high = (middle, high) if wait <= plan.wait_target_seconds else (low, middle)
    return Thresholds(low, full)


@dataclass(frozen=True)
class Overload:
    seconds_until_full: float
    refused_share: float


def overload(plan: Plan, rate: float) -> Overload | None:
    """What a sustained rate does to a bounded queue, using averages only."""
    full = plan.workers / plan.job_seconds
    if rate <= full:
        return None
    return Overload(plan.queue_limit / (rate - full), 1 - full / rate)


def workers_needed(rate: float, job_seconds: float, target: float) -> int:
    return math.ceil(round(in_progress(rate, job_seconds) / target, 9))


def resource_use(resource: Resource, rate: float, job_seconds: float) -> float:
    """Share of a shared limit that this rate uses. Above 1.0 it is the bottleneck."""
    demand = {
        "per_second": rate,
        "per_minute": rate * 60,
        "concurrent": in_progress(rate, job_seconds),
    }[resource.unit]
    return demand * resource.per_job / resource.limit
