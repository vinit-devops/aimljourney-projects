"""The risk committee's rule: which controls bring a risk inside the agreed appetite?"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Literal

from .contracts import Appetite, Control, Portfolio, Range, Risk


@dataclass(frozen=True)
class Exposure:
    expected_loss: float
    severe_chance: float


@dataclass(frozen=True)
class Verdict:
    decision: Literal["approved", "conditions", "refused"]
    required: tuple[Control, ...] = ()  # controls that must exist before launch
    reason: str = "inside the appetite"

    @property
    def cost(self) -> float:
        return sum(c.cost for c in self.required)


def mean(r: Range) -> float:
    return (r.low + r.likely + r.high) / 3  # of a triangular distribution


def share_above(r: Range, limit: float) -> float:
    """Chance that a triangular draw exceeds the limit."""
    if limit <= r.low:
        return 1.0
    if limit >= r.high:
        return 0.0
    width = r.high - r.low
    if limit < r.likely:
        return 1 - (limit - r.low) ** 2 / (width * (r.likely - r.low))
    return (r.high - limit) ** 2 / (width * (r.high - r.likely))


def exposure(risk: Risk, controls: Sequence[Control], appetite: Appetite) -> Exposure:
    """Events are treated as independent of each other, and so are the controls."""
    rate = mean(risk.per_year) * math.prod(c.keeps for c in controls)
    severe_rate = rate * share_above(risk.damage, appetite.severe_damage)
    return Exposure(rate * mean(risk.damage), 1 - math.exp(-severe_rate))


def acceptable(found: Exposure, appetite: Appetite) -> bool:
    inside = found.expected_loss <= appetite.expected_loss
    return inside and found.severe_chance <= appetite.severe_chance


def cheapest_controls(risk: Risk, appetite: Appetite) -> tuple[Control, ...] | None:
    """The cheapest extra controls that bring this risk inside, or None if nothing does."""
    present = [c for c in risk.controls if c.in_place]
    missing = [c for c in risk.controls if not c.in_place]
    working = [
        extra
        for size in range(len(missing) + 1)
        for extra in combinations(missing, size)
        if acceptable(exposure(risk, [*present, *extra], appetite), appetite)
    ]
    return min(working, key=lambda e: (sum(c.cost for c in e), len(e))) if working else None


def committee(portfolio: Portfolio, initiative: str) -> Verdict:
    required: list[Control] = []
    for risk in (r for r in portfolio.risks if r.initiative == initiative):
        extra = cheapest_controls(risk, portfolio.appetite)
        if extra is None:
            left = exposure(risk, risk.controls, portfolio.appetite)
            chance = f"{left.severe_chance:.0%} a year of a severe event"
            return Verdict("refused", (), f"{risk.event}: {chance} with every control")
        required += extra
    if not required:
        return Verdict("approved")
    names = ", ".join(c.name for c in required)
    return Verdict("conditions", tuple(required), f"needs {names}")
