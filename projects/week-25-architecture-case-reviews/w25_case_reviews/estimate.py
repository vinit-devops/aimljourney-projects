"""Back-of-envelope arithmetic, and the requirement checks built on it."""

from dataclasses import dataclass

from .contracts import Case, Estimates, Load, Option

SECONDS_PER_DAY = 86_400
DAYS_PER_MONTH = 30
BYTES_PER_NUMBER = 4  # float32
INDEX_OVERHEAD = 1.5  # assumption: graph links and metadata on top of raw vectors
OPERATORS = {"<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}


@dataclass(frozen=True)
class Result:
    requirement: str
    metric: str
    actual: float
    op: str
    limit: float
    passed: bool


def average_qps(load: Load) -> float:
    return load.daily_requests / SECONDS_PER_DAY


def monthly_cost(load: Load, option: Option) -> float:
    millions = load.daily_requests * DAYS_PER_MONTH * option.token_multiplier / 1e6
    per_request = load.input_tokens * option.price_in + load.output_tokens * option.price_out
    return option.fixed_monthly + millions * per_request


def estimate(load: Load, option: Option) -> Estimates:
    peak = average_qps(load) * load.peak_factor
    index_bytes = load.chunks * load.dimensions * BYTES_PER_NUMBER * INDEX_OVERHEAD
    return Estimates(
        peak_qps=peak,
        peak_tokens_per_second=peak * load.output_tokens * option.token_multiplier,
        index_gb=index_bytes / 1e9,
        log_gb=load.daily_requests * load.retention_days * load.log_kb / 1e6,
        monthly_cost=monthly_cost(load, option),
    )


def check(case: Case, option: Option, load: Load | None = None) -> list[Result]:
    """Test one option against every requirement, at the given load or the case's own."""
    load = load or case.load
    numbers = estimate(load, option)
    values = option.facts | {
        "monthly_cost": numbers.monthly_cost,
        "headroom": option.capacity_tps / numbers.peak_tokens_per_second,
        "component_count": float(len(option.components)),
    }
    return [
        Result(
            r.id,
            r.metric,
            values[r.metric],
            r.op,
            r.limit,
            OPERATORS[r.op](values[r.metric], r.limit),
        )
        for r in case.requirements
    ]


def failures(case: Case, option: Option, load: Load | None = None) -> list[Result]:
    return [r for r in check(case, option, load) if not r.passed]


def viable(case: Case) -> list[Option]:
    """Options that pass everything, cheapest first."""
    passing = [o for o in case.options if not failures(case, o)]
    return sorted(passing, key=lambda o: monthly_cost(case.load, o))


def tipping_point(case: Case, option: Option, field: str) -> float | None:
    """The value of one load field at which a passing option first fails. None if past 100x."""

    def breaks(value: float) -> bool:
        return bool(failures(case, option, case.load.model_copy(update={field: value})))

    low = float(getattr(case.load, field))
    high = low * 100
    if breaks(low):
        return low
    if not breaks(high):
        return None
    for _ in range(60):  # every metric here moves in one direction as load grows
        middle = (low + high) / 2
        low, high = (low, middle) if breaks(middle) else (middle, high)
    return high
