"""Monthly cost in whole cents, for a low, base and high month. All prices are examples."""

from .contracts import Hearing, Option


def monthly_cents(hearing: Hearing, option: Option, requests: int) -> int:
    p = option.prices
    tokens = (
        hearing.input_tokens * p.input_per_million + hearing.output_tokens * p.output_per_million
    )
    servers = -(-requests // p.requests_per_server) if p.server_monthly else 0  # Rounded up.
    return (
        -(-requests * tokens // 1_000_000)
        + servers * p.server_monthly
        + p.fixed_monthly
        + p.staff_hours * hearing.hourly_rate
    )


def cost_range(hearing: Hearing, option: Option) -> dict[str, int]:
    return {k: monthly_cents(hearing, option, n) for k, n in hearing.monthly_requests.items()}


def break_even(hearing: Hearing, one: Option, other: Option, top: int = 20_000_000) -> int | None:
    """The first volume, in steps of 10,000 requests, at which the cheaper option changes."""

    def cheaper(requests: int) -> bool:
        return monthly_cents(hearing, one, requests) <= monthly_cents(hearing, other, requests)

    first = cheaper(10_000)
    return next((n for n in range(20_000, top + 1, 10_000) if cheaper(n) != first), None)


def euros(cents: float) -> str:
    return f"{cents / 100:,.0f} euros"
