"""Replicas with a cold start, a price, and in the case of spot capacity a sudden end."""

import random
from dataclasses import dataclass, field

from .assumptions import Prices, ReplicaSpec, Strict

NOTICE_SECONDS = 120  # the warning before a spot machine is taken away


class Strategy(Strict):
    """How GPUs are bought. `share` is the part of a GPU that one replica gets."""

    name: str
    spot: bool = False  # half of the minimum stays on demand, everything else is spot
    share: float = 1.0
    # Two processes on one card interfere, so half a GPU does less than half the work.
    sharing_efficiency: float = 1.0
    interruptions_per_hour: float = 0.0


ON_DEMAND = Strategy(name="on-demand")
MIXED_SPOT = Strategy(name="mixed spot", spot=True, interruptions_per_hour=0.5)
SHARED = Strategy(name="shared GPU", share=0.5, sharing_efficiency=0.9)
STRATEGIES = {"on-demand": ON_DEMAND, "mixed": MIXED_SPOT, "shared": SHARED}


@dataclass(eq=False)
class Running:
    arrival: float
    tokens: int
    admitted: float
    work_left: float


@dataclass(eq=False)
class Replica:
    ready_at: float
    hour_price: float
    spot: bool
    ends_at: float  # infinite for on-demand
    capacity: float
    work_per_second: float
    draining: bool = False
    jobs: list[Running] = field(default_factory=list)
    used_tokens: int = 0

    def accepts(self, now: float, tokens: int) -> bool:
        return (
            not self.draining
            and self.ready_at <= now
            and self.used_tokens + tokens <= self.capacity
        )

    def work(self, seconds: float, fastest: float) -> list[Running]:
        """Share the compute between all running requests and return the finished ones."""
        if not self.jobs:
            return []
        each = min(fastest, self.work_per_second / len(self.jobs)) * seconds
        for job in self.jobs:
            job.work_left -= each
        done = [job for job in self.jobs if job.work_left <= 0]
        if done:
            self.jobs = [job for job in self.jobs if job.work_left > 0]
            self.used_tokens -= sum(job.tokens for job in done)
        return done


class Fleet:
    def __init__(
        self, spec: ReplicaSpec, prices: Prices, strategy: Strategy, steady: int, rng: random.Random
    ) -> None:
        self._spec = spec
        self._prices = prices
        self._strategy = strategy
        self._steady = steady
        self._rng = rng
        self.replicas: list[Replica] = []
        self.cost = 0.0
        self.interruptions = 0

    @property
    def wanted(self) -> list[Replica]:
        """Replicas that count for the scaler: ready or starting, but not on their way out."""
        return [r for r in self.replicas if not r.draining]

    def start(self, now: float, warm: bool = False) -> None:
        strategy, spec = self._strategy, self._spec
        steady = sum(not r.spot for r in self.wanted)
        spot = strategy.spot and steady >= self._steady
        rate = strategy.interruptions_per_hour / 3600
        ends = now + self._rng.expovariate(rate) if spot and rate else float("inf")
        price = self._prices.gpu_hour_spot if spot else self._prices.gpu_hour_on_demand
        self.replicas.append(
            Replica(
                ready_at=now if warm else now + spec.cold_start_seconds,
                hour_price=price * strategy.share,
                spot=spot,
                ends_at=ends,
                capacity=spec.tokens_in_flight * strategy.share,
                work_per_second=spec.work_per_second * strategy.share * strategy.sharing_efficiency,
            )
        )

    def resize(self, now: float, desired: int) -> None:
        while len(self.wanted) < desired:
            self.start(now)
        # Give up machines that are not ready yet first, then spot, then the least busy.
        extra = sorted(self.wanted, key=lambda r: (r.ready_at <= now, not r.spot, len(r.jobs)))
        for replica in extra[: max(len(extra) - desired, 0)]:
            replica.draining = True

    def reclaim(self, now: float) -> list[Running]:
        """Warn spot machines that end soon, and remove those whose time is up.

        Returns the requests that were cut off. They have lost their progress.
        """
        lost: list[Running] = []
        for replica in self.replicas:
            if now >= replica.ends_at - NOTICE_SECONDS and not replica.draining:
                replica.draining = True
                self.interruptions += 1
            if now >= replica.ends_at:
                lost += replica.jobs
                replica.jobs = []
        self.replicas = [r for r in self.replicas if r.jobs or not r.draining]
        return lost

    def bill(self, seconds: float) -> None:
        """A starting machine costs the same as a working one."""
        self.cost += sum(r.hour_price for r in self.replicas) * seconds / 3600
