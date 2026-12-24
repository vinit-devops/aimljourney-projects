"""Two load tests: a repeatable queue simulation for the gate and real timings for learning."""

import cProfile
import heapq
import io
import math
import pstats
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass

from .quality import cases
from .service import AnswerService

# Simulated cost of a request: a fixed part plus a part for every word the service reads.
BASE_MS = 4.0
MS_PER_WORD = 0.01


@dataclass(frozen=True)
class Latency:
    p50_ms: float
    p95_ms: float


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def workload(count: int, seed: int = 24) -> list[tuple[str, str]]:
    """Popular questions repeat, as they do in real traffic, so the cache matters."""
    rng = random.Random(seed)
    pool = cases()
    return [
        (f"demo-{c.tenant}", c.question)
        for c in (pool[int(len(pool) * rng.random() ** 2)] for _ in range(count))
    ]


def simulate_load(service: AnswerService, per_second: float, workers: int = 2) -> Latency:
    """Run real requests, count their work, then replay the work through a simulated queue."""
    rng = random.Random(24)
    free_at = [0.0] * workers
    now = 0.0
    latencies: list[float] = []
    for token, question in workload(2000):
        before = service.work.words_read
        service.ask(token, question)
        busy = BASE_MS + MS_PER_WORD * (service.work.words_read - before)
        now += rng.expovariate(per_second) * 1000
        begin = max(now, heapq.heappop(free_at))
        heapq.heappush(free_at, begin + busy)
        latencies.append(begin + busy - now)
    return Latency(percentile(latencies, 50), percentile(latencies, 95))


def measure(service: AnswerService, count: int) -> Latency:
    """Real wall-clock time on this machine, one request after another."""
    times: list[float] = []
    for token, question in workload(count):
        started = time.perf_counter()
        service.ask(token, question)
        times.append((time.perf_counter() - started) * 1000)
    return Latency(percentile(times, 50), percentile(times, 95))


def profile(service: AnswerService, count: int = 500) -> str:
    """Where the time goes. Call counts repeat exactly. Seconds depend on your machine."""
    profiler = cProfile.Profile()
    requests = workload(count)
    profiler.enable()
    for token, question in requests:
        service.ask(token, question)
    profiler.disable()
    text = io.StringIO()
    stats = pstats.Stats(profiler, stream=text).strip_dirs().sort_stats("cumulative")
    stats.print_stats(6)
    return "\n".join(line for line in text.getvalue().splitlines() if line.strip())
