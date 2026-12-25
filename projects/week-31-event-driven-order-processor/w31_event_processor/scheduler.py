"""Who gets the next free worker? A simulation on a virtual clock with two rules to compare."""

import heapq
import random
from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Job:
    shop: str
    arrived: float
    seconds: float


class FirstCome:
    def __init__(self) -> None:
        self.waiting: deque[Job] = deque()

    def add(self, job: Job) -> None:
        self.waiting.append(job)

    def take(self) -> Job | None:
        return self.waiting.popleft() if self.waiting else None

    def finished(self, job: Job) -> None:
        return None


class FairByShop:
    """Serve the shop that has used the least worker time, with a cap on how many it runs."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.waiting: dict[str, deque[Job]] = defaultdict(deque)
        self.used: dict[str, float] = defaultdict(float)
        self.running: dict[str, int] = defaultdict(int)

    def add(self, job: Job) -> None:
        if not self.waiting[job.shop] and not self.running[job.shop]:
            # A shop that was away must not cash in its absence and block everyone else.
            busy = [self.used[s] for s in self.waiting if self.waiting[s] or self.running[s]]
            self.used[job.shop] = max(self.used[job.shop], min(busy, default=0.0))
        self.waiting[job.shop].append(job)

    def take(self) -> Job | None:
        ready = [s for s, jobs in self.waiting.items() if jobs and self.running[s] < self.cap]
        if not ready:
            return None
        shop = min(ready, key=lambda s: (self.used[s], s))
        self.running[shop] += 1
        job = self.waiting[shop].popleft()
        self.used[shop] += job.seconds
        return job

    def finished(self, job: Job) -> None:
        self.running[job.shop] -= 1


def workload(big: int, small: int, seed: int = 31) -> list[Job]:
    """One shop imports `big` jobs at once. Two others send `small` each during a minute."""
    rng = random.Random(seed)
    jobs = [Job("big", 0.0, 1.0) for _ in range(big)]
    for shop in ("fern", "gale"):
        jobs += [Job(shop, rng.uniform(0, 60), 1.0) for _ in range(small)]
    return sorted(jobs, key=lambda j: j.arrived)


def simulate(
    jobs: list[Job], queue: FirstCome | FairByShop, workers: int
) -> dict[str, list[float]]:
    waits: dict[str, list[float]] = defaultdict(list)
    events = [(job.arrived, n, "arrive", job) for n, job in enumerate(jobs)]
    heapq.heapify(events)
    count, idle = len(events), workers
    while events:
        now, _, kind, job = heapq.heappop(events)
        if kind == "arrive":
            queue.add(job)
        else:
            queue.finished(job)
            idle += 1
        while idle and (following := queue.take()):
            idle -= 1
            waits["big" if following.shop == "big" else "small"].append(now - following.arrived)
            heapq.heappush(events, (now + following.seconds, count, "finish", following))
            count += 1
    return {shop: sorted(values) for shop, values in waits.items()}
