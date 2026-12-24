"""Command line entry point. Run `uv run python -m w10_durable_runtime --help`."""

import argparse
import sys
import time
from pathlib import Path

from .experiments import (
    CrashResult,
    all_visits,
    cancel_at,
    crash_and_recover,
    memory_and_checkpoints,
    scratch,
    stale_worker,
    start,
)
from .store import Store
from .worker import CRASH_POINTS, Crash, Worker

HEADER = f"  {'killed at':20}{'ends as':>11}{'orders':>8}{'messages':>10}{'model calls':>13}"


def show(r: CrashResult) -> None:
    mark = "" if (r.orders, r.messages) == (1, 1) else "  DUPLICATE"
    print(f"  {r.point:20}{r.status:>11}{r.orders:>8}{r.messages:>10}{r.model_calls:>13}{mark}")


def demo() -> int:
    print("1. One run without trouble")
    with scratch() as folder:
        start(folder)
        worker = Worker(folder)
        worker.run_until_idle()
        for row in worker.store.history("run-1"):
            print(f"  checkpoint {row['seq']}  next: {row['step']:9}{row['state']}")
    print("\n2. Kill the worker process, start another, count what happened outside")
    print(HEADER)
    visits = ["claimed:1", "step_ran:2", "mid_commit:6", "committed:6"]
    visits += ["effect_taken:1", "effect_sent:1", "effect_recorded:1"]
    results = [crash_and_recover(v) for v in visits]
    for result in results:
        show(result)
    print("  Same crash, but the supplier ignores idempotency keys:")
    show(crash_and_recover("effect_sent:1", idempotent=False))
    print("\n3. A worker wakes up after losing its lease and tries to save an old step")
    for fenced in (True, False):
        r = stale_worker(fenced)
        label = "with fencing" if fenced else "without fencing"
        print(f"  {label:17}refused: {r.refused!s:7}finished run is now: {r.status_after}", end="")
        print(f", orders {r.orders}")
    print("\n4. Cancel a run")
    for moment in ("before the order", "while it is being sent", "after the order"):
        status, orders, undone = cancel_at(moment)
        print(f"  {moment:24}{status}, orders {orders}, cancellations sent {undone}")
    print("\n5. The supplier is down for its first requests (simulated time)")
    for failures in (0, 2, 9):
        with scratch() as folder:
            start(folder)
            worker = Worker(folder, failures=failures)
            seconds = worker.run_until_idle()
            run = worker.store.run("run-1")
            why = f", {run['error']}" if run["error"] else ""
            orders = len(worker.outside.effects("place_order"))
            print(f"  {failures} failures: {run['status']} after {seconds} s, orders {orders}{why}")
    print("\n6. Checkpoints and memory are different things")
    for line in memory_and_checkpoints():
        print(f"  {line}")
    return 0 if all(r.killed and r.orders == r.messages == 1 for r in results) else 1


def sweep(receiver: str) -> int:
    print(HEADER)
    bad = 0
    visits = all_visits()
    for visit in visits:
        result = crash_and_recover(visit, idempotent=receiver == "idempotent")
        show(result)
        bad += (result.status, result.orders, result.messages) != ("succeeded", 1, 1)
    print(f"{len(visits)} crashes, {bad} with a wrong outcome")
    return 1 if bad else 0


def overhead(steps: int) -> None:
    """Real time on this machine, so the numbers change from run to run."""
    with scratch() as folder:
        store = Store(folder / "runtime.db")
        timings: dict[str, float] = {}
        for mode in ("FULL", "NORMAL", "OFF"):
            store.db.execute(f"PRAGMA synchronous = {mode}")
            began = time.perf_counter()
            for n in range(steps):
                store.create(f"{mode}-{n}", {"machine": "pump-4"}, "look_up")
            timings[mode] = (time.perf_counter() - began) / steps * 1000
    for mode, milliseconds in timings.items():
        print(f"  synchronous={mode:7}{milliseconds:.3f} ms for each saved checkpoint")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w10_durable_runtime", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="crash, fence, cancel, retry and remember")
    one = commands.add_parser("sweep", help="kill a worker at every possible point")
    one.add_argument("--receiver", choices=["idempotent", "naive"], default="idempotent")
    crash = commands.add_parser("crash", help="kill a worker at one point")
    crash.add_argument("point", help=f"name:visit, names are {', '.join(CRASH_POINTS)}")
    crash.add_argument("--receiver", choices=["idempotent", "naive"], default="idempotent")
    cost = commands.add_parser("overhead", help="time checkpoints on this machine")
    cost.add_argument("--steps", type=int, default=200)
    worker = commands.add_parser("worker", help="work on the runs in a folder until idle")
    worker.add_argument("folder", type=Path)
    worker.add_argument("--crash")
    worker.add_argument("--receiver", choices=["idempotent", "naive"], default="idempotent")
    args = parser.parse_args(argv)
    if args.command == "demo":
        return demo()
    if args.command == "sweep":
        return sweep(args.receiver)
    if args.command == "crash":
        if args.point.partition(":")[0] not in CRASH_POINTS:
            print(f"unknown crash point {args.point}", file=sys.stderr)
            return 2
        result = crash_and_recover(args.point, args.receiver == "idempotent")
        print(HEADER)
        show(result)
        if not result.killed:
            print("  the run never reached that visit, so nothing was killed")
    elif args.command == "overhead":
        overhead(args.steps)
    else:
        idempotent = args.receiver == "idempotent"
        Worker(args.folder, crash=Crash(args.crash), idempotent=idempotent).run_until_idle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
