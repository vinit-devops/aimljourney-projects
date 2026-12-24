"""Command line entry point. Run `uv run python -m w21_autoscaling --help`."""

import argparse
import sys

from .assumptions import Assumptions, load_assumptions
from .economics import break_even, managed_cost_per_1000_good
from .fleet import MIXED_SPOT, STRATEGIES
from .scaler import Signal
from .simulate import Result, simulate
from .traffic import Request, make_traffic

SIGNALS: tuple[Signal, ...] = ("cpu", "queue", "tokens")
HEADER = (
    f"{'':22}{'good':>7}{'slow':>7}{'gave up':>9}{'cut off':>9}{'wait p95':>10}"
    f"{'peak':>6}{'GPU $':>8}{'$/1k good':>11}"
)


def row(label: str, r: Result) -> str:
    cost = "none" if r.cost_per_1000_good is None else f"{r.cost_per_1000_good:.2f}"
    return (
        f"{label:22}{r.success:>7.1%}{r.slow:>7}{r.gave_up:>9}{r.cut_off:>9}{r.wait_p95:>9.0f}s"
        f"{r.peak_replicas:>6}{r.gpu_cost:>8.2f}{cost:>11}"
    )


def load(data: Assumptions, level: str, seed: int) -> tuple[list[Request], int]:
    chosen = data.traffic_levels[level]
    return make_traffic(chosen.requests_per_second, seed), chosen.minimum_gpus


def signals(
    data: Assumptions,
    level: str,
    chosen: tuple[Signal, ...] = SIGNALS,
    minimum: int | None = None,
    target: float | None = None,
    seed: int = 1,
) -> None:
    traffic, planned = load(data, level, seed)
    print(HEADER)
    for signal in chosen:
        floor = minimum or planned
        result = simulate(
            traffic, data, signal=signal, minimum_gpus=floor, target=target, seed=seed
        )
        print(row(signal, result))


def cold_starts(data: Assumptions, level: str, seconds: list[int], seed: int) -> None:
    traffic, minimum = load(data, level, seed)
    print(HEADER)
    for value in seconds:
        spec = data.replica.model_copy(update={"cold_start_seconds": value})
        changed = data.model_copy(update={"replica": spec})
        print(
            row(f"cold start {value}s", simulate(traffic, changed, minimum_gpus=minimum, seed=seed))
        )


def strategies(data: Assumptions, levels: list[str], interruptions: float, seed: int) -> None:
    print(HEADER)
    for level in levels:
        traffic, minimum = load(data, level, seed)
        for strategy in STRATEGIES.values():
            if strategy.name == MIXED_SPOT.name:
                strategy = strategy.model_copy(update={"interruptions_per_hour": interruptions})
            result = simulate(traffic, data, strategy=strategy, minimum_gpus=minimum, seed=seed)
            print(row(f"{level:8}{strategy.name}", result))
        managed = managed_cost_per_1000_good(traffic, data.prices)
        share = data.prices.managed_success_share
        print(f"{level:8}{'managed API':14}{share:>7.1%} assumed{'':38}{managed:>13.2f}")


def show_break_even(data: Assumptions, level: str, seed: int) -> None:
    traffic, minimum = load(data, level, seed)
    managed = managed_cost_per_1000_good(traffic, data.prices)
    print(f"GPU cost per request taken from the {level} level. Operations cost")
    print(f"${data.prices.monthly_operations:,.0f} a month, and at least one GPU always runs.")
    for strategy in STRATEGIES.values():
        run = simulate(traffic, data, strategy=strategy, minimum_gpus=minimum, seed=seed)
        own = run.cost_per_1000_good
        if own is None or run.success < data.targets.good_share:
            print(f"  {strategy.name:12} not comparable, only {run.success:.1%} good answers")
            continue
        result = break_even(managed, own, strategy.share, data.prices)
        volume = result.monthly_requests
        verdict = (
            "never pays off"
            if volume is None
            else f"pays off from {volume / 1e6:.1f} million requests a month"
        )
        print(f"  {strategy.name:12} ${own:.2f} against ${managed:.2f} per 1,000: {verdict}")


def demo(data: Assumptions) -> None:
    print("SIMULATED: three hours of invented traffic, example prices, no real GPU\n")
    print("1. Which signal should start new replicas? Medium traffic")
    signals(data, "medium")
    print("\n2. The same traffic, token signal, different cold starts")
    cold_starts(data, "medium", [0, 120, 240, 600], 1)
    print("\n3. Three traffic levels, three ways to buy GPUs, and a managed API")
    strategies(data, list(data.traffic_levels), MIXED_SPOT.interruptions_per_hour, 1)
    print("\n4. When does hosting it yourself pay off?")
    show_break_even(data, "high", 1)


def seconds_list(value: str) -> list[int]:
    numbers = [int(part) for part in value.split(",")]
    if min(numbers) < 0:
        raise argparse.ArgumentTypeError("seconds cannot be negative")
    return numbers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w21_autoscaling", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    data = load_assumptions()
    levels = list(data.traffic_levels)
    made = {}
    for name, text in {
        "demo": "run all four comparisons",
        "signals": "compare scaling signals",
        "coldstart": "compare cold start times",
        "strategies": "compare ways to buy GPUs at one traffic level",
        "breakeven": "find the volume at which self-hosting pays off",
    }.items():
        made[name] = commands.add_parser(name, help=text)
        if name != "demo":
            default = "high" if name == "breakeven" else "medium"
            made[name].add_argument("--level", choices=levels, default=default)
            made[name].add_argument("--seed", type=int, default=1)
    made["signals"].add_argument("--minimum", type=int, help="GPUs that always run")
    made["signals"].add_argument("--signal", choices=SIGNALS)
    made["signals"].add_argument("--target", type=float, help="value per replica to aim for")
    made["coldstart"].add_argument("--seconds", type=seconds_list, default=[0, 120, 240, 600])
    made["strategies"].add_argument("--interruptions", type=float, default=0.5, help="per hour")
    made["breakeven"].add_argument("--operations", type=float, help="dollars per month")
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            demo(data)
            return 0
        print("SIMULATED")
        if args.command == "signals":
            chosen: tuple[Signal, ...] = (args.signal,) if args.signal else SIGNALS
            if args.target is not None and not args.signal:
                raise ValueError("--target needs --signal, because each signal has its own unit")
            signals(data, args.level, chosen, args.minimum, args.target, args.seed)
        elif args.command == "coldstart":
            cold_starts(data, args.level, args.seconds, args.seed)
        elif args.command == "strategies":
            if args.interruptions < 0:
                raise ValueError("interruptions cannot be negative")
            strategies(data, [args.level], args.interruptions, args.seed)
        else:
            if args.operations is not None:
                prices = data.prices.model_copy(update={"monthly_operations": args.operations})
                data = data.model_copy(update={"prices": prices})
            show_break_even(data, args.level, args.seed)
    except ValueError as exc:
        print(f"Cannot simulate this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
