"""An open-loop load generator: requests start on schedule, whether or not others have finished."""

import asyncio
import math
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class Sample:
    """Times in milliseconds. `first` includes any delay between the schedule and the start."""

    first: float
    per_token: float
    total: float


@dataclass(frozen=True)
class Result:
    rate: float
    samples: tuple[Sample, ...]
    seconds: float
    cpu_seconds: float
    memory_mb: float


def percentile(values: Sequence[float], share: float) -> float:
    """Nearest rank: a value that really occurred."""
    if not values:
        raise ValueError("no values")
    ranked = sorted(values)
    return ranked[max(0, math.ceil(len(ranked) * share - 1e-9) - 1)]


def arrivals(rate: float, count: int, seed: int) -> list[float]:
    """Random gaps with a fixed average, the usual model for independent users."""
    rng, now, times = random.Random(seed), 0.0, []
    for _ in range(count):
        now += rng.expovariate(rate)
        times.append(now)
    return times


def sample_from(due: float, stamps: Sequence[float]) -> Sample:
    """Time per output token leaves the first token out, because that one includes the wait."""
    gaps = max(1, len(stamps) - 1)
    return Sample(
        first=(stamps[0] - due) * 1000,
        per_token=(stamps[-1] - stamps[0]) / gaps * 1000,
        total=(stamps[-1] - due) * 1000,
    )


async def one(client: httpx.AsyncClient, due: float, tokens: int) -> Sample:
    await asyncio.sleep(max(0.0, due - time.perf_counter()))
    stamps = []
    async with client.stream("POST", "/generate", params={"tokens": tokens}) as response:
        response.raise_for_status()
        async for _ in response.aiter_lines():
            stamps.append(time.perf_counter())
    return sample_from(due, stamps)


async def run(url: str, rate: float, count: int, tokens: int, seed: int = 27) -> Result:
    limits = httpx.Limits(max_connections=None)
    async with httpx.AsyncClient(base_url=url, timeout=60, limits=limits) as client:
        before = (await client.get("/stats")).json()
        start = time.perf_counter()
        due = [start + t for t in arrivals(rate, count, seed)]
        samples = await asyncio.gather(*(one(client, d, tokens) for d in due))
        seconds = time.perf_counter() - start
        after = (await client.get("/stats")).json()
    cpu = after["cpu_seconds"] - before["cpu_seconds"]
    return Result(rate, tuple(samples), seconds, cpu, after["memory_mb"])


async def leave_early(url: str, tokens: int, read: int) -> dict[str, float]:
    """Read a few tokens, hang up, and wait until the engine is idle again."""
    async with httpx.AsyncClient(base_url=url, timeout=60) as client:
        async with client.stream("POST", "/generate", params={"tokens": tokens}) as response:
            seen = 0
            async for _ in response.aiter_lines():
                seen += 1
                if seen == read:
                    break
        for _ in range(3000):
            stats = (await client.get("/stats")).json()
            if not stats["busy"]:
                return stats
            await asyncio.sleep(0.02)
    raise TimeoutError("the engine never became idle")
