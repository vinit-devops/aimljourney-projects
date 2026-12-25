"""Monte Carlo forecasts, and how a measurement changes them.

Each draw is one possible future: a value, an adoption level and a speed. A measurement does
not replace the forecast. It gives more weight to the futures that would have produced it.
"""

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from .contracts import Initiative, Measurement, Portfolio, Range

DRAWS = 3000
ADOPTION_NOISE = 0.05  # assumption: a usage survey is off by about 5 points
VALUE_NOISE = 0.15  # assumption: a value measurement is off by about 15%


@dataclass(frozen=True)
class Draw:
    value: float
    adoption: float
    months_to_half: float

    def using(self, months_live: float) -> float:
        """The S-shaped adoption curve: slow start, steep middle, flat end."""
        steepness = 4 / self.months_to_half
        return self.adoption / (1 + math.exp(-steepness * (months_live - self.months_to_half)))


@dataclass(frozen=True)
class Forecast:
    p10: float
    p50: float
    p90: float
    chance: float  # of a result above zero
    effective: float  # how many draws still carry weight


def sample(initiative: Initiative, seed: int, count: int = DRAWS) -> list[Draw]:
    rng = random.Random(f"{seed}:{initiative.id}")  # own stream, so items don't disturb others

    def draw(r: Range) -> float:
        return rng.triangular(r.low, r.high, r.likely)

    return [
        Draw(draw(initiative.value), draw(initiative.adoption), draw(initiative.months_to_half))
        for _ in range(count)
    ]


def weigh(draws: list[Draw], evidence: Sequence[Measurement]) -> list[float]:
    """Bayes' rule by importance weighting. No evidence gives every draw the same weight."""
    logs = [0.0] * len(draws)
    for m in evidence:
        for i, draw in enumerate(draws):
            logs[i] -= ((draw.using(m.months_live) - m.adoption) / ADOPTION_NOISE) ** 2 / 2
            if m.value_at_full is not None:
                off = (draw.value - m.value_at_full) / (VALUE_NOISE * max(m.value_at_full, 1e-9))
                logs[i] -= off**2 / 2
    top = max(logs)  # subtracting it avoids weights that all round down to zero
    weights = [math.exp(x - top) for x in logs]
    total = sum(weights)
    return [w / total for w in weights]


def summarise(results: list[float], weights: list[float]) -> Forecast:
    ranked = sorted(zip(results, weights, strict=True))
    marks, seen = [], 0.0
    targets = [0.1, 0.5, 0.9]
    for result, weight in ranked:
        seen += weight
        while len(marks) < 3 and seen >= targets[len(marks)] - 1e-9:
            marks.append(result)
    chance = sum(w for r, w in ranked if r > 0)
    return Forecast(marks[0], marks[1], marks[2], chance, 1 / sum(w * w for w in weights))


def run_result(initiative: Initiative, draw: Draw, first: int, last: int) -> float:
    """Value minus running cost over live months first..last."""
    earned = sum(draw.value * draw.using(t) for t in range(first, last + 1))
    return earned - initiative.run_cost * max(0, last - first + 1)


def whole(
    portfolio: Portfolio, initiative: Initiative, launch: int, extra_cost: float, seed: int
) -> Forecast:
    """The complete result, building included, if it goes live at the start of `launch`."""
    build = initiative.build_people * initiative.build_months * portfolio.person_month
    live = portfolio.value_months - launch + 1
    people = initiative.run_people * portfolio.person_month * live
    draws = sample(initiative, seed)
    results = [run_result(initiative, d, 1, live) - people - build - extra_cost for d in draws]
    return summarise(results, [1 / len(draws)] * len(draws))


def remaining(
    portfolio: Portfolio,
    initiative: Initiative,
    launch: int,
    now: int,
    evidence: Sequence[Measurement],
    seed: int,
) -> Forecast:
    """What carrying on from `now` is worth. Money already spent is left out on purpose."""
    draws = sample(initiative, seed)
    first, last = now - launch + 1, portfolio.value_months - launch + 1
    people = initiative.run_people * portfolio.person_month * max(0, last - first + 1)
    results = [run_result(initiative, d, max(1, first), last) - people for d in draws]
    return summarise(results, weigh(draws, evidence))
