"""Run traffic through a fleet that a scaler resizes every 15 seconds."""

import math
import random
from collections import deque
from dataclasses import dataclass

from .assumptions import Assumptions
from .fleet import ON_DEMAND, Fleet, Running, Strategy
from .scaler import Load, Signal, make_scaler
from .traffic import DURATION, Request

STEP = 2.0
DECIDE_EVERY = 15.0
# The host processor only feeds the GPU, so it stays mostly idle even when the GPU is full.
CPU_IDLE, CPU_BUSY = 0.10, 0.35


@dataclass(frozen=True)
class Result:
    requests: int
    good: int
    slow: int
    gave_up: int
    cut_off: int
    wait_p95: float
    gpu_cost: float
    peak_replicas: int
    interruptions: int

    @property
    def success(self) -> float:
        return self.good / self.requests if self.requests else 0.0

    @property
    def cost_per_1000_good(self) -> float | None:
        return self.gpu_cost / self.good * 1000 if self.good else None


def simulate(
    traffic: list[Request],
    assumptions: Assumptions,
    *,
    signal: Signal = "tokens",
    strategy: Strategy = ON_DEMAND,
    minimum_gpus: int = 1,
    maximum_gpus: int = 40,
    target: float | None = None,
    seed: int = 1,
) -> Result:
    spec, targets = assumptions.replica, assumptions.targets
    capacity = spec.tokens_in_flight * strategy.share
    if any(r.tokens > capacity for r in traffic):
        raise ValueError(f"a request needs more than the {capacity:.0f} tokens of one replica")
    # Limits are given in GPUs, so that strategies with several replicas per GPU compare fairly.
    minimum, maximum = (round(n / strategy.share) for n in (minimum_gpus, maximum_gpus))
    scaler = make_scaler(signal, capacity, minimum, maximum, target)
    steady = max(minimum // 2, 1)
    fleet = Fleet(spec, assumptions.prices, strategy, steady, random.Random(seed))
    for _ in range(minimum):
        fleet.start(0.0, warm=True)
    upcoming = deque(traffic)
    waiting: deque[Request] = deque()
    waits: list[float] = []
    good = slow = gave_up = cut_off = peak = 0
    decide_at = now = 0.0

    # Traffic ends at DURATION. Requests that are still in the system may finish.
    while now < DURATION or upcoming or waiting or any(r.jobs for r in fleet.replicas):
        # A cut-off stream cannot be continued elsewhere, so it is a failure, not a retry.
        cut_off += len(fleet.reclaim(now))
        while upcoming and upcoming[0].arrival <= now:
            waiting.append(upcoming.popleft())
        while waiting and now - waiting[0].arrival > targets.give_up_seconds:
            waits.append(now - waiting.popleft().arrival)
            gave_up += 1
        while waiting:
            request = waiting[0]
            open_replicas = [r for r in fleet.replicas if r.accepts(now, request.tokens)]
            if not open_replicas:
                break
            best = min(open_replicas, key=lambda r: r.used_tokens / r.capacity)
            work = request.output + request.prompt * spec.prompt_work_share
            best.jobs.append(Running(request.arrival, request.tokens, now, work))
            best.used_tokens += request.tokens
            waiting.popleft()
        for replica in fleet.replicas:
            for job in replica.work(STEP, spec.fastest_request_per_second):
                wait = job.admitted - job.arrival
                waits.append(wait)
                if wait <= targets.wait_seconds:
                    good += 1
                else:
                    slow += 1
        if now >= decide_at:
            decide_at += DECIDE_EVERY
            load = _observe(fleet, waiting, now, spec.fastest_request_per_second)
            fleet.resize(now, scaler.desired(now, len(fleet.wanted), load))
        peak = max(peak, len(fleet.replicas))
        fleet.bill(STEP)
        now += STEP

    return Result(
        requests=len(traffic),
        good=good,
        slow=slow,
        gave_up=gave_up,
        cut_off=cut_off,
        wait_p95=sorted(waits)[math.ceil(0.95 * len(waits)) - 1] if waits else 0.0,
        gpu_cost=fleet.cost,
        peak_replicas=peak,
        interruptions=fleet.interruptions,
    )


def _observe(fleet: Fleet, waiting: deque[Request], now: float, fastest: float) -> Load:
    ready = [r for r in fleet.replicas if r.ready_at <= now]
    busy = sum(min(len(r.jobs) * fastest / r.work_per_second, 1.0) for r in ready)
    return Load(
        ready=len(ready),
        cpu=CPU_IDLE * len(ready) + (CPU_BUSY - CPU_IDLE) * busy,
        waiting=len(waiting),
        tokens=sum(r.used_tokens for r in ready) + sum(r.tokens for r in waiting),
    )
