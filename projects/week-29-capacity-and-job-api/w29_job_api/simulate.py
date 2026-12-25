"""Drive the real JobStore on a virtual clock. Arrivals and job times are simulated."""

import heapq
import random
from dataclasses import dataclass

from .contracts import JobRequest, Plan
from .store import JobStore, Limits, QueueFull


@dataclass(frozen=True)
class Outcome:
    offered: int
    refused: int
    p95_wait_seconds: float
    busy_share: float
    first_refusal_seconds: float | None
    deepest_queue: int


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))] if ordered else 0.0


def simulate(plan: Plan, rate: float, seconds: float, seed: int = 29) -> Outcome:
    """An open loop: arrivals follow their own schedule and never wait for the service."""
    rng = random.Random(seed)
    now = 0.0
    ids = iter(range(10_000_000))
    limits = Limits(plan.queue_limit, plan.queue_limit, lease_ms=3_600_000)
    store = JobStore(":memory:", lambda: round(now * 1000), limits, lambda: f"{next(ids):08d}")
    request = JobRequest(kind="summarise", document="meeting.txt")
    events: list[tuple[float, int, str, str]] = [(rng.expovariate(rate), 0, "arrive", "")]
    sequence, idle, arrived = 1, plan.workers, {}
    waits: list[float] = []
    offered = refused = deepest = 0
    busy, first_refusal = 0.0, None
    while events:
        now, _, kind, job_id = heapq.heappop(events)
        if kind == "arrive":
            offered += 1
            try:
                job, _ = store.submit("acme", f"request-{offered}", request)
                arrived[job.id] = now
            except QueueFull:
                refused += 1
                first_refusal = now if first_refusal is None else first_refusal
            if (following := now + rng.expovariate(rate)) < seconds:
                heapq.heappush(events, (following, sequence, "arrive", ""))
                sequence += 1
        else:
            store.finish(job_id, 1, True, "simulated")
            idle += 1
        while idle and (lease := store.lease()):
            idle -= 1
            took = rng.expovariate(1 / plan.job_seconds)
            waits.append(now - arrived.pop(lease.job.id))
            busy += max(0.0, min(took, seconds - now))
            heapq.heappush(events, (now + took, sequence, "finish", lease.job.id))
            sequence += 1
        deepest = max(deepest, store.depth())
    store.close()
    share = busy / (plan.workers * seconds)
    return Outcome(offered, refused, percentile(waits, 0.95), share, first_refusal, deepest)
