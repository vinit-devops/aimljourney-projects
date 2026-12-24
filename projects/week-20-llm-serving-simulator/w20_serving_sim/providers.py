"""Compare ways to buy inference: rule out what is not allowed, then price what is left."""

import math
from dataclasses import dataclass

from .workload import FIXTURES, Request, Strict

HOURS_PER_MONTH = 730
SECONDS_PER_DAY = 86_400


class Option(Strict):
    name: str
    input_price_per_million: float
    output_price_per_million: float
    gpu_hour_price: float
    monthly_operations: float
    minimum_replicas: int
    data_stays_in_account: bool
    custom_weights: bool


class Catalogue(Strict):
    note: str
    peak_factor: float
    options: list[Option]


@dataclass(frozen=True)
class Quote:
    option: str
    replicas: int
    monthly_cost: float
    blocked_by: str | None


def load_catalogue() -> Catalogue:
    return Catalogue.model_validate_json((FIXTURES / "providers.json").read_text())


def compare(
    catalogue: Catalogue,
    sample: list[Request],
    requests_per_day: int,
    good_per_second: float,
    *,
    data_must_stay: bool = False,
    needs_custom_weights: bool = False,
) -> list[Quote]:
    """`good_per_second` is what one GPU sustains within the latency targets."""
    if good_per_second <= 0:
        raise ValueError("one GPU must sustain some good requests")
    monthly = requests_per_day * 365 / 12
    prompt = sum(r.prompt for r in sample) / len(sample)
    output = sum(r.output for r in sample) / len(sample)
    peak = requests_per_day / SECONDS_PER_DAY * catalogue.peak_factor
    quotes = []
    for option in catalogue.options:
        blocked = None
        if data_must_stay and not option.data_stays_in_account:
            blocked = "data leaves the account"
        elif needs_custom_weights and not option.custom_weights:
            blocked = "cannot run custom weights"
        replicas = 0
        if option.gpu_hour_price:
            replicas = max(math.ceil(peak / good_per_second), option.minimum_replicas)
        tokens = prompt * option.input_price_per_million + output * option.output_price_per_million
        cost = (
            option.monthly_operations
            + monthly * tokens / 1_000_000
            + replicas * option.gpu_hour_price * HOURS_PER_MONTH
        )
        quotes.append(Quote(option.name, replicas, cost, blocked))
    return quotes


def cheapest(quotes: list[Quote]) -> Quote | None:
    return min((q for q in quotes if not q.blocked_by), key=lambda q: q.monthly_cost, default=None)
