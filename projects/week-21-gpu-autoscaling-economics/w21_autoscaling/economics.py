"""Compare a price per token with a price per hour, including the people who run it."""

from dataclasses import dataclass

from .assumptions import Prices
from .traffic import Request

HOURS_PER_MONTH = 730


@dataclass(frozen=True)
class BreakEven:
    managed_per_1000: float
    own_per_1000: float
    monthly_requests: float | None  # None when the own service never becomes cheaper


def managed_cost_per_1000_good(traffic: list[Request], prices: Prices) -> float:
    """Failed calls are billed too in this model, so the price per good answer rises."""
    prompt = sum(r.prompt for r in traffic)
    output = sum(r.output for r in traffic)
    bill = prompt * prices.managed_input_per_million + output * prices.managed_output_per_million
    return bill / 1e6 / (len(traffic) * prices.managed_success_share) * 1000


def monthly_own(requests: float, own_per_1000: float, floor_gpus: float, prices: Prices) -> float:
    """People, plus GPUs. The smallest fleet is paid for even without any traffic."""
    floor = floor_gpus * prices.gpu_hour_on_demand * HOURS_PER_MONTH
    return prices.monthly_operations + max(floor, requests / 1000 * own_per_1000)


def break_even(
    managed_per_1000: float, own_per_1000: float, floor_gpus: float, prices: Prices
) -> BreakEven:
    """The volume at which both monthly bills are equal.

    Two conditions must hold: the saving per request has to pay for operations, and the managed
    bill has to exceed the fixed floor of operations plus the smallest fleet.
    """
    saving = managed_per_1000 - own_per_1000
    if saving <= 0:
        return BreakEven(managed_per_1000, own_per_1000, None)
    floor = floor_gpus * prices.gpu_hour_on_demand * HOURS_PER_MONTH
    needed = max(
        prices.monthly_operations / saving, (prices.monthly_operations + floor) / managed_per_1000
    )
    return BreakEven(managed_per_1000, own_per_1000, needed * 1000)
