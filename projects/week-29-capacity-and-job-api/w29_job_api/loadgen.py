"""A small load generator for the real app: real HTTP semantics, real asyncio, real clock.

Open loop sends on a schedule whatever the service does, and counts latency from the moment a
request was due. Closed loop lets each user wait for its answer first, so a slow service quietly
slows the test down too.
"""

import asyncio
import random
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from .app import LOCAL_WORKER_KEY, Settings, create_app
from .simulate import percentile
from .store import JobStore, Limits

Send = Callable[[int], Awaitable[int]]


@dataclass
class Report:
    statuses: Counter[int]
    latencies: list[float]

    @property
    def sent(self) -> int:
        return sum(self.statuses.values())


def schedule(rate: float, seconds: float, rng: random.Random) -> list[float]:
    due, now = [], rng.expovariate(rate)
    while now < seconds:
        due.append(now)
        now += rng.expovariate(rate)
    return due


async def open_loop(send: Send, due: list[float]) -> Report:
    report, start = Report(Counter(), []), time.perf_counter()

    async def one(number: int, at: float) -> None:
        await asyncio.sleep(max(0.0, start + at - time.perf_counter()))
        report.statuses[await send(number)] += 1
        report.latencies.append(time.perf_counter() - start - at)

    async with asyncio.TaskGroup() as group:
        for number, at in enumerate(due):
            group.create_task(one(number, at))
    return report


async def closed_loop(send: Send, users: int, seconds: float) -> Report:
    report, start = Report(Counter(), []), time.perf_counter()
    numbers = iter(range(10_000_000))

    async def user() -> None:
        while (began := time.perf_counter()) - start < seconds:
            report.statuses[await send(next(numbers))] += 1
            report.latencies.append(time.perf_counter() - began)

    async with asyncio.TaskGroup() as group:
        for _ in range(users):
            group.create_task(user())
    return report


@dataclass(frozen=True)
class Measured:
    sent: int
    accepted: int
    refused: int
    finished: int
    p95_submit_ms: float
    p95_wait_ms: float


async def measure(
    rate: float, workers: int, job_ms: float, seconds: float, queue: int, users: int = 0
) -> Measured:
    """Submit through the real app while workers lease through it. `users` > 0 is a closed loop."""
    start = time.perf_counter()
    store = JobStore(
        ":memory:", lambda: int((time.perf_counter() - start) * 1000), Limits(queue, queue)
    )
    app = create_app(store, Settings(jobs_per_second=workers / (job_ms / 1000)))
    rng = random.Random(29)
    waits: list[float] = []
    finished = 0
    finished_jobs: dict[str, asyncio.Event] = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://jobs.test"
    ) as client:
        worker_headers = {"X-Worker-Key": LOCAL_WORKER_KEY}

        async def work() -> None:
            nonlocal finished
            while True:
                reply = await client.post("/v1/leases", headers=worker_headers)
                if reply.status_code == 204:
                    await asyncio.sleep(0.002)
                    continue
                lease = reply.json()
                waits.append(store.clock() - lease["job"]["created_ms"])
                await asyncio.sleep(rng.expovariate(1 / (job_ms / 1000)))
                await client.post(
                    f"/v1/jobs/{lease['job']['id']}/complete",
                    json={"fence": lease["fence"], "result": "simulated"},
                    headers=worker_headers,
                )
                finished += 1
                finished_jobs.setdefault(lease["job"]["id"], asyncio.Event()).set()

        async def send(number: int) -> int:
            reply = await client.post(
                "/v1/jobs",
                json={"kind": "summarise", "document": "meeting.txt"},
                headers={"X-API-Key": "local-acme", "Idempotency-Key": f"request-{number}"},
            )
            if users and reply.status_code == 202:  # a closed-loop user waits for the result
                done = finished_jobs.setdefault(reply.json()["id"], asyncio.Event())
                await done.wait()
            return reply.status_code

        pool = [asyncio.create_task(work()) for _ in range(workers)]
        if users:
            report = await closed_loop(send, users, seconds)
        else:
            report = await open_loop(send, schedule(rate, seconds, rng))
        for task in pool:
            task.cancel()
        await asyncio.gather(*pool, return_exceptions=True)
    store.close()
    accepted = report.statuses[202]
    return Measured(
        report.sent,
        accepted,
        report.sent - accepted,
        finished,
        percentile(report.latencies, 0.95) * 1000,
        percentile(waits, 0.95),
    )
