"""Command line entry point. Run `uv run python -m w20_serving_sim --help`."""

import argparse
import asyncio
import sys

from .engine import Run, simulate_continuous, simulate_static, static_batch_size
from .loopback import StubSettings, benchmark, make_stub, serve
from .metrics import Summary, confidence_interval, summarise, summarise_run
from .providers import cheapest, compare, load_catalogue
from .workload import Mix, Profile, load_mix, load_profile, make_requests

COUNT = 240
HEADER = (
    f"{'':24}{'TTFT p50':>9}{'TTFT p95':>9}{'TPOT p95':>9}{'gap p95':>9}{'tok/s':>7}"
    f"{'good':>10}{'$/1k good':>11}"
)


def row(label: str, s: Summary, digits: int = 2) -> str:
    cost = "none" if s.cost_per_1000_good is None else f"{s.cost_per_1000_good:.2f}"
    good = f"{s.good}/{s.completed + s.failed}"
    return (
        f"{label:24}{s.ttft_p50:>8.{digits}f}s{s.ttft_p95:>8.{digits}f}s{s.tpot_p95 * 1000:>7.0f}ms"
        f"{s.gap_p95 * 1000:>7.0f}ms{s.tokens_per_second:>7.0f}{good:>10}{cost:>11}"
    )


def continuous(
    profile: Profile, mix: Mix, concurrency: int | None, chunk: int | None, seed: int = 1
) -> tuple[Run, Summary]:
    requests = make_requests(mix, COUNT, seed)
    run = simulate_continuous(requests, profile, concurrency, chunk)
    return run, summarise_run(run, mix.targets, profile.gpu_hour_price)


def demo(profile: Profile, mix: Mix) -> None:
    targets = mix.targets
    print("SIMULATED: one imaginary GPU, invented speeds and prices, 240 synthetic requests")
    print(f"good = TTFT within {targets.ttft_s:g}s and TPOT within {targets.tpot_ms:g}ms\n")
    size = static_batch_size(profile, mix.max_prompt, mix.max_output)
    print(f"1. Static batches of {size} against continuous batching, chunk 512")
    print(HEADER)
    requests = make_requests(mix, COUNT, seed=1)
    for concurrency in (4, 16, 48):
        static = simulate_static(requests, profile, concurrency, size)
        summary = summarise_run(static, targets, profile.gpu_hour_price)
        print(row(f"{concurrency:>2} clients  static", summary))
        print(
            row(
                f"{concurrency:>2} clients  continuous",
                continuous(profile, mix, concurrency, 512)[1],
            )
        )

    print("\n2. How much prompt goes into one step, 16 clients")
    print(HEADER)
    for chunk in (None, 1024, 256, 64):
        label = "whole prompts" if chunk is None else f"chunk {chunk}"
        print(row(label, continuous(profile, mix, 16, chunk)[1]))

    print("\n3. Less KV cache memory, 48 clients, chunk 512")
    for blocks in (4800, 1200, 600, 200):
        small = profile.model_copy(update={"kv_blocks": blocks})
        run, summary = continuous(small, mix, 48, 512)
        print(
            f"{blocks:>6} blocks: {run.preemptions:>4} preemptions,"
            f" {len(run.rejected):>2} rejected,"
            f" TTFT p95 {summary.ttft_p95:>5.1f}s, {summary.tokens_per_second:>5.0f} tok/s"
        )

    print("\n4. Same settings, ten seeds, 16 clients")
    runs = [continuous(profile, mix, 16, 512, seed)[1].ttft_p95 for seed in range(1, 11)]
    mean, half = confidence_interval(runs)
    print(f"TTFT p95 from {min(runs):.2f}s to {max(runs):.2f}s, mean {mean:.2f}s +/- {half:.2f}s")

    print("\n5. Which way to buy it? Example prices, monthly")
    choose(profile, mix, [5_000, 100_000, 1_000_000], data_must_stay=False)


def choose(profile: Profile, mix: Mix, volumes: list[int], data_must_stay: bool) -> None:
    # Capacity comes from the best of three load levels, not from the unloaded server.
    capacity = max(continuous(profile, mix, n, 512)[1].good_per_second for n in (4, 16, 48))
    sample = make_requests(mix, COUNT, seed=1)
    print(f"one GPU sustains {capacity:.2f} good requests per second in this simulation")
    for volume in volumes:
        quotes = compare(load_catalogue(), sample, volume, capacity, data_must_stay=data_must_stay)
        best = cheapest(quotes)
        cells = [
            f"{q.option} blocked ({q.blocked_by})"
            if q.blocked_by
            else f"{q.option} ${q.monthly_cost:,.0f}"
            + (f" ({q.replicas} GPU)" if q.replicas else "")
            for q in quotes
        ]
        print(f"{volume:>9,}/day: " + ", ".join(cells))
        print(f"{'':15}cheapest allowed: {best.option if best else 'none'}")


async def measure(levels: list[int], requests: int, tokens: int, limit: int) -> None:
    targets = load_mix().targets
    print("MEASURED: real loopback timings of a stub that sleeps. This is not model performance.")
    print(HEADER.replace("$/1k good", "failed"))
    async with serve(make_stub(StubSettings(max_active=limit))) as url:
        for level in levels:
            result = await benchmark(url, level, requests, tokens)
            failed = sum(result.failures.values())
            summary = summarise(result.timings, failed, result.seconds, targets, 0)
            line = row(f"{level:>2} clients", summary, digits=3)[: -len(f"{'':>11}")]
            print(f"{line}{failed:>11}")
            for reason, count in sorted(result.failures.items()):
                print(f"{'':12}{count} x {reason}")


def number_list(value: str) -> list[int]:
    try:
        numbers = [int(part) for part in value.split(",")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use whole numbers such as 1,8,32") from exc
    if min(numbers) < 1:
        raise argparse.ArgumentTypeError("every number must be at least 1")
    return numbers


def positive(value: str) -> int:
    return number_list(value)[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w20_serving_sim", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the five simulated comparisons")
    load = commands.add_parser("load", help="simulate one setup you choose")
    load.add_argument("--clients", type=number_list, default=[16], help="closed loop, e.g. 4,16,48")
    load.add_argument("--rate", type=float, help="open loop instead: requests per second")
    load.add_argument("--chunk", type=int, default=512, help="tokens per step, 0 for whole prompts")
    load.add_argument("--blocks", type=positive, help="KV cache size in blocks")
    load.add_argument("--seed", type=int, default=1)
    pick = commands.add_parser("choose", help="price the three ways to buy inference")
    pick.add_argument("--volumes", type=number_list, default=[100_000], help="requests per day")
    pick.add_argument("--data-must-stay", action="store_true")
    bench = commands.add_parser("bench", help="measure a stub server on this machine")
    bench.add_argument("--clients", type=number_list, default=[1, 8, 32])
    bench.add_argument("--requests", type=positive, default=64)
    bench.add_argument("--tokens", type=positive, default=30)
    bench.add_argument("--server-limit", type=positive, default=32)
    args = parser.parse_args(argv)
    profile, mix = load_profile(), load_mix()

    if args.command == "demo":
        demo(profile, mix)
    elif args.command == "choose":
        choose(profile, mix, args.volumes, args.data_must_stay)
    elif args.command == "bench":
        asyncio.run(measure(args.clients, args.requests, args.tokens, args.server_limit))
    else:
        if args.chunk < 0 or (args.rate is not None and args.rate <= 0):
            print("--chunk cannot be negative and --rate must be above 0", file=sys.stderr)
            return 2
        if args.blocks:
            profile = profile.model_copy(update={"kv_blocks": args.blocks})
        print("SIMULATED\n" + HEADER)
        for level in [None] if args.rate else args.clients:
            requests = make_requests(mix, COUNT, args.seed, args.rate)
            run = simulate_continuous(requests, profile, level, args.chunk or None)
            label = f"{args.rate:g} requests/s" if level is None else f"{level:>2} clients"
            print(row(label, summarise_run(run, mix.targets, profile.gpu_hour_price)))
            print(f"{'':4}{run.preemptions} preemptions, {len(run.rejected)} rejected,", end=" ")
            print(f"peak {run.peak_blocks} of {profile.kv_blocks} blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
