"""Managed API or your own GPUs? Every price and speed here is an example to replace."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Assumptions:
    price_in: float = 0.40  # per million tokens, managed
    price_out: float = 1.60
    gpu_hour: float = 3.0
    gpu_tokens_per_second: float = 900  # at the latency you accept, from your own load test
    peak_factor: float = 3  # busiest hour against the average hour
    spare_gpus: int = 1  # so that one can fail
    people_month: float = 6000  # on-call, upgrades, security patches
    input_tokens: int = 1500
    output_tokens: int = 300


@dataclass(frozen=True)
class Bill:
    managed: float
    self_hosted: float
    gpus: int
    used: float  # share of the paid GPU time that makes tokens


def monthly(requests_per_day: float, a: Assumptions) -> Bill:
    millions = requests_per_day * 30 / 1e6
    managed = millions * (a.input_tokens * a.price_in + a.output_tokens * a.price_out)
    average = requests_per_day * a.output_tokens / 86_400
    gpus = math.ceil(average * a.peak_factor / a.gpu_tokens_per_second) + a.spare_gpus
    own = gpus * a.gpu_hour * 24 * 30 + a.people_month
    return Bill(managed, own, gpus, average / (gpus * a.gpu_tokens_per_second))


def break_even(a: Assumptions, limit: float = 1e8) -> float | None:
    """First daily volume, in steps of 1,000, from which your own GPUs cost less.

    The cost of GPUs rises in jumps, so this scans instead of halving an interval.
    """
    for thousands in range(1, int(limit / 1000)):
        bill = monthly(thousands * 1000, a)
        if bill.self_hosted < bill.managed:
            return thousands * 1000.0
    return None
