"""Split a time-to-first-token target over the stages of a request. Simulated, not measured."""

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from .load import percentile


@dataclass(frozen=True)
class Stage:
    name: str
    median: float  # milliseconds, an assumption
    p95: float
    group: str = ""  # stages with the same group run at the same time
    optional: bool = False  # may be skipped when time is short

    def draw(self, rng: random.Random) -> float:
        """Log-normal: usually near the median, now and then much slower."""
        spread = math.log(self.p95 / self.median) / 1.645
        return self.median * math.exp(rng.gauss(0, spread))


STAGES = [
    Stage("network and TLS", 25, 60),
    Stage("check the caller", 8, 20),
    Stage("document search", 70, 400, group="lookups"),
    Stage("customer profile", 30, 150, group="lookups"),
    Stage("rerank passages", 90, 160, optional=True),
    Stage("wait for the engine", 40, 200),
    Stage("read the prompt", 180, 320),
]


@dataclass(frozen=True)
class Waterfall:
    p50: float
    p95: float
    skipped: float  # share of requests that left out an optional stage
    sum_of_p95: float


def simulate(
    stages: Sequence[Stage], target: float, skip: bool, runs: int = 5000, seed: int = 27
) -> Waterfall:
    """With `skip`, an optional stage runs only if a slow run of it would still fit the target."""
    rng = random.Random(seed)
    totals, skipped = [], 0
    for _ in range(runs):
        elapsed, previous, slowest = 0.0, "", 0.0
        for number, stage in enumerate(stages):
            took = stage.draw(rng)  # always drawn, so both variants see the same bad luck
            later = sum(s.median for s in stages[number + 1 :])
            if skip and stage.optional and elapsed + stage.p95 + later > target:
                skipped += 1
                continue
            if stage.group and stage.group == previous:
                elapsed += max(0.0, took - slowest)  # only the slowest in a group counts
                slowest = max(slowest, took)
            else:
                elapsed, slowest = elapsed + took, took
            previous = stage.group
        totals.append(elapsed)
    return Waterfall(
        percentile(totals, 0.5),
        percentile(totals, 0.95),
        skipped / runs,
        sum(s.p95 for s in stages),
    )


def bars(stages: Sequence[Stage], scale: float = 14) -> list[str]:
    """One row per stage at its median, placed where it starts."""
    lines, start, group_start, previous = [], 0.0, 0.0, ""
    for stage in stages:
        begin = group_start if stage.group and stage.group == previous else start
        group_start, previous = begin, stage.group
        blocks = "#" * max(1, round(stage.median / scale))
        lines.append(f"{stage.name:20}{stage.median:5.0f} ms  {' ' * round(begin / scale)}{blocks}")
        start = max(start, begin + stage.median)
    return lines
