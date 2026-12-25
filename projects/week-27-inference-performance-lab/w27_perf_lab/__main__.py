"""Command line entry point. Run `uv run python -m w27_perf_lab --help`."""

import argparse
import asyncio
import sys

from . import proofs
from .budget import STAGES, bars, simulate
from .hosting import Assumptions, break_even, monthly
from .load import Result, leave_early, percentile, run
from .server import FAULTS, running, serve


def demo(target: float) -> None:
    print("Counts and models only. Run `measure` for real timings.\n")
    print("1. Work on the event loop, 6 requests arriving together")
    for name, blocking in (("before", True), ("after", False)):
        loop, worker = proofs.loop_work(blocking)
        print(f"  {name:8}{loop:4} units on the loop, {worker:4} on worker threads")
    print("\n2. Bytes written to stream one answer")
    sizes = [100, 200, 400, 800]
    print("  tokens  " + "".join(f"{n:>10}" for n in sizes) + "   per doubling")
    for name, cumulative in (("before", True), ("after", False)):

        def count(n: int, repeat: bool = cumulative) -> int:
            return proofs.bytes_streamed(repeat, n)

        factors = proofs.growth(count, sizes)
        row = "".join(f"{count(n):>10,}" for n in sizes)
        print(f"  {name:8}{row}   x{factors[-1]:.1f}")
    print("\n3. A 200-step job cancelled at step 5")
    for name, flag in (("before", False), ("after", True)):
        cancelled, done = proofs.steps_after_cancel(flag)
        print(f"  {name:8}task says cancelled: {cancelled}, steps really done: {done}")
    show_budget(target)
    show_hosting([20_000, 200_000, 1_000_000], Assumptions())


def show_budget(target: float) -> None:
    print(f"\n4. Time to first token, target {target:.0f} ms at p95 (simulated from assumptions)")
    print("\n".join("  " + line for line in bars(STAGES)))
    full, trimmed = simulate(STAGES, target, False), simulate(STAGES, target, True)
    print(f"  Adding up every stage's p95 gives {full.sum_of_p95:.0f} ms, which is too gloomy")
    for name, w in (("always rerank", full), ("skip when late", trimmed)):
        verdict = "ok" if w.p95 <= target else "over"
        print(f"  {name:16}p50 {w.p50:4.0f}  p95 {w.p95:4.0f} {verdict:5} skipped {w.skipped:.0%}")


def show_hosting(volumes: list[int], a: Assumptions) -> None:
    print("\n5. Managed or self-hosted, per month (example prices)")
    for volume in volumes:
        b = monthly(volume, a)
        print(
            f"  {volume:>9,} a day  managed {b.managed:8,.0f}  own {b.self_hosted:8,.0f}"
            f"  ({b.gpus} GPUs, {b.used:.0%} used)"
        )
    point = break_even(a)
    print(f"  Own GPUs first cost less at {point:,.0f} a day" if point else "  Managed always wins")


def show_result(r: Result) -> None:
    first = [s.first for s in r.samples]
    each = [s.per_token for s in r.samples]
    print(
        f"{r.rate:7g}{percentile(first, 0.5):10.0f}{percentile(first, 0.95):9.0f}"
        f"{percentile(each, 0.5):10.1f}{percentile(each, 0.95):9.1f}"
        f"{len(r.samples) / r.seconds:9.1f}{r.cpu_seconds / r.seconds:8.0%}{r.memory_mb:8.0f}"
    )


def measure(fault: str, rates: list[float], requests: int, tokens: int) -> None:
    print(f"Measured on this machine. Fault: {fault}. {requests} requests of {tokens} tokens each")
    print("   rate  TTFT p50      p95  TPOT p50      p95   done/s     CPU  MB max")
    for rate in rates:
        with running(fault) as url:  # a fresh process, so memory and queues start empty
            show_result(asyncio.run(run(url, rate, requests, tokens)))


def cancel(tokens: int, read: int) -> None:
    print(f"A client asks for {tokens} tokens, reads {read} and hangs up. Measured over HTTP")
    for fault in ("ignore-cancel", "none"):
        with running(fault) as url:
            stats = asyncio.run(leave_early(url, tokens, read))
        made, wasted = stats["tokens"], stats["wasted_tokens"]
        print(f"  fault {fault:14}{made:6.0f} tokens made, {wasted:6.0f} for nobody")


def memory(tokens: int) -> None:
    print("Peak memory of events waiting for a slow reader, by tracemalloc")
    for name, cumulative in (("before", True), ("after", False)):
        sizes = (tokens, tokens * 2)
        row = [f"{n} tokens {proofs.peak_memory(cumulative, n) / 1e6:.2f} MB" for n in sizes]
        print(f"  {name:8}{', '.join(row)}")


def rate_list(text: str) -> list[float]:
    rates = [float(part) for part in text.split(",")]
    if min(rates) <= 0:
        raise argparse.ArgumentTypeError("rates must be positive")
    return rates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w27_perf_lab", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo").add_argument("--target", type=float, default=840)
    m = commands.add_parser("measure", help="run real load against a local server")
    m.add_argument("--fault", choices=FAULTS, default="none")
    m.add_argument("--rates", type=rate_list, default=[5, 15, 40], help="requests per second")
    m.add_argument("--requests", type=int, default=30)
    m.add_argument("--tokens", type=int, default=20)
    c = commands.add_parser("cancel", help="hang up early and count wasted tokens")
    c.add_argument("--tokens", type=int, default=400)
    c.add_argument("--read", type=int, default=5)
    commands.add_parser("memory").add_argument("--tokens", type=int, default=1000)
    h = commands.add_parser("hosting", help="compare managed and self-hosted cost")
    h.add_argument("--per-day", type=int, default=200_000)
    h.add_argument("--gpu-hour", type=float, default=3.0)
    h.add_argument("--tokens-per-second", type=float, default=900)
    commands.add_parser("serve").add_argument("--fault", choices=FAULTS, default="none")
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo(args.target)
    elif args.command == "measure":
        measure(args.fault, args.rates, args.requests, args.tokens)
    elif args.command == "cancel":
        cancel(args.tokens, args.read)
    elif args.command == "memory":
        memory(args.tokens)
    elif args.command == "hosting":
        own = Assumptions(gpu_hour=args.gpu_hour, gpu_tokens_per_second=args.tokens_per_second)
        show_hosting([args.per_day], own)
    else:
        serve(args.fault)
    return 0


if __name__ == "__main__":
    sys.exit(main())
