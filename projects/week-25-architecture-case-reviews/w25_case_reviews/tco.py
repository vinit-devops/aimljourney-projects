"""Total cost of ownership when nobody knows the inputs exactly."""

import json
import random
from pathlib import Path

from pydantic import model_validator

from .contracts import FIXTURES, Strict


class Range(Strict):
    low: float
    likely: float
    high: float

    @model_validator(mode="after")
    def ordered(self) -> "Range":
        if not 0 <= self.low <= self.likely <= self.high:
            raise ValueError("a range must satisfy 0 <= low <= likely <= high")
        return self

    def draw(self, rng: random.Random) -> float:
        return rng.triangular(self.low, self.high, self.likely)


class Offer(Strict):
    upfront: Range
    monthly: Range
    per_case: Range


class Comparison(Strict):
    buy_p10: float
    buy_p50: float
    buy_p90: float
    build_p10: float
    build_p50: float
    build_p90: float
    build_wins: float


def load_offers(path: Path = FIXTURES / "tco.json") -> dict[str, Offer]:
    return {k: Offer.model_validate(v) for k, v in json.loads(path.read_text()).items()}


def total(upfront: float, monthly: float, per_case: float, cases: float, months: int) -> float:
    return upfront + months * (monthly + cases * per_case)


def likely_total(offer: Offer, cases: float, months: int) -> float:
    return total(offer.upfront.likely, offer.monthly.likely, offer.per_case.likely, cases, months)


def break_even(buy: Offer, build: Offer, months: int) -> float | None:
    """Monthly volume above which building is cheaper, using the likely values."""
    saving_per_case = (buy.per_case.likely - build.per_case.likely) * months
    extra_fixed = likely_total(build, 0, months) - likely_total(buy, 0, months)
    if saving_per_case <= 0:
        return None
    return max(0.0, extra_fixed / saving_per_case)


def compare(
    buy: Offer, build: Offer, cases: float, months: int, draws: int = 4000, seed: int = 25
) -> Comparison:
    rng = random.Random(seed)

    def sample(offer: Offer) -> float:
        parts = (offer.upfront.draw(rng), offer.monthly.draw(rng), offer.per_case.draw(rng))
        return total(*parts, cases, months)

    pairs = [(sample(buy), sample(build)) for _ in range(draws)]
    bought, built = (sorted(side) for side in zip(*pairs, strict=True))
    at = [int(draws * share) for share in (0.1, 0.5, 0.9)]
    return Comparison(
        buy_p10=bought[at[0]],
        buy_p50=bought[at[1]],
        buy_p90=bought[at[2]],
        build_p10=built[at[0]],
        build_p50=built[at[1]],
        build_p90=built[at[2]],
        build_wins=sum(b < a for a, b in pairs) / draws,
    )
