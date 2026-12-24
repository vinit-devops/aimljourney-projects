"""Turn token timestamps into the numbers people compare: TTFT, TPOT, throughput and cost."""

import math
import statistics
from collections.abc import Sequence as Seq
from dataclasses import dataclass
from itertools import pairwise

from .engine import Run
from .workload import Targets

# Two-sided 95% Student t values by degrees of freedom. Few runs need wide intervals.
T95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26}


@dataclass(frozen=True)
class Timing:
    """One answer: when it was requested and when each token arrived, in seconds."""

    issued: float
    token_times: Seq[float]

    @property
    def ttft(self) -> float:
        return self.token_times[0] - self.issued

    @property
    def tpot(self) -> float:
        """Average time per output token after the first."""
        gaps = len(self.token_times) - 1
        return (self.token_times[-1] - self.token_times[0]) / gaps if gaps else 0.0

    @property
    def longest_gap(self) -> float:
        return max((b - a for a, b in pairwise(self.token_times)), default=0.0)


@dataclass(frozen=True)
class Summary:
    completed: int
    failed: int
    ttft_p50: float
    ttft_p95: float
    tpot_p95: float
    gap_p95: float
    tokens_per_second: float
    good: int
    good_per_second: float
    cost_per_1000_good: float | None


def percentile(values: Seq[float], share: float) -> float:
    """Nearest-rank percentile: always a value that really occurred."""
    if not values:
        return math.nan
    ordered = sorted(values)
    return ordered[max(math.ceil(share * len(ordered)) - 1, 0)]


def summarise(
    timings: list[Timing], failed: int, seconds: float, targets: Targets, hour_price: float
) -> Summary:
    """A request is good when it finished and met both latency targets."""
    good = sum(t.ttft <= targets.ttft_s and t.tpot * 1000 <= targets.tpot_ms for t in timings)
    ttft = [t.ttft for t in timings]
    return Summary(
        completed=len(timings),
        failed=failed,
        ttft_p50=percentile(ttft, 0.5),
        ttft_p95=percentile(ttft, 0.95),
        tpot_p95=percentile([t.tpot for t in timings], 0.95),
        gap_p95=percentile([t.longest_gap for t in timings], 0.95),
        tokens_per_second=sum(len(t.token_times) for t in timings) / seconds if seconds else 0.0,
        good=good,
        good_per_second=good / seconds if seconds else 0.0,
        # The whole bill is divided by good requests, so slow answers make each good one dearer.
        cost_per_1000_good=hour_price * seconds / 3600 / good * 1000 if good else None,
    )


def summarise_run(run: Run, targets: Targets, hour_price: float) -> Summary:
    timings = [Timing(s.issued, s.token_times) for s in run.finished]
    return summarise(timings, len(run.rejected), run.seconds, targets, hour_price)


def confidence_interval(values: Seq[float]) -> tuple[float, float]:
    """Mean and 95% half-width across independent runs."""
    if not 2 <= len(values) <= 10:
        raise ValueError("use between 2 and 10 runs")
    spread = statistics.stdev(values) / math.sqrt(len(values))
    return statistics.fmean(values), T95[len(values) - 1] * spread
