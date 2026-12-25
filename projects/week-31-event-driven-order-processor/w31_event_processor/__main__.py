"""Command line entry point. Run `uv run python -m w31_event_processor --help`."""

import argparse
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from .scheduler import FairByShop, FirstCome, simulate, workload
from .service import Event
from .system import System, storefront_events

CRASH_POINTS = ("payments:after_effect", "payments:before_ack", "orders:after_publish")


def summary(system: System) -> str:
    return ", ".join(
        f"{n} {state}" for state, n in sorted(Counter(system.states().values()).items())
    )


def show_saga(system: System, order: str) -> None:
    for record in system.broker.everything("order-events"):
        event = Event.model_validate_json(record.body)
        if event.key == order:
            print(f"    {event.seq}. {event.data['state']}")
    reason = system.orders.db.execute("SELECT reason FROM orders WHERE id = ?", (order,)).fetchone()
    print(f"    because: {reason[0]}")


def demo(args: argparse.Namespace, folder: Path) -> None:
    events = storefront_events(24)
    broken = Event(id="order-900/1", type="order.placed", key="order-900", seq=1, data={
        "shop": "fern", "sku": "lamp", "qty": "two", "cents": 4000})  # fmt: skip
    cancel = Event(id="order-900/2", type="order.cancelled", key="order-900", seq=2)

    print("24 invented orders, four services, each with its own SQLite database\n")
    system = System(folder)
    system.publish(events)
    system.run(skip=("order-page",))
    print("1. Every order ends in one of two ways")
    print(f"  {summary(system)}, audit problems: {len(system.audit())}")
    print("  order-007, step by step:")
    show_saga(system, "order-007")

    print("\n2. The customer's page is a copy, and it is behind")
    row = system.orders.db.execute(
        "SELECT last FROM emitted WHERE topic = 'order-events' AND key = 'order-001'"
    ).fetchone()
    lag = system.broker.lag("order-page", "order-events")
    print(f"  {lag} events behind. Page says {system.page.read('order-001')!r}", end="")
    print(f", or {system.page.read('order-001', row[0])!r} to someone who saw version {row[0]}")
    system.run()
    print(f"  after catching up: {system.page.read('order-001', row[0])!r}")

    print("\n3. The whole history arrives again, shuffled")
    before = system.effects()
    sent = system.replay(copies=1, seed=31)
    system.run()
    skipped = sum(s.counts["duplicate"] for s in system.services)
    print(f"  {sent} old events published again, {skipped} recognised as duplicates")
    print(f"  business effects changed: {system.effects() != before}")

    print("\n4. A poisoned message")
    system.publish([broken, cancel])
    system.run()
    letter = system.dead_letters()[0]
    print(f"  set aside after 3 tries: {letter['error']} in {broken.id}")
    print(f"  order-900 exists: {'order-900' in system.states()}, its cancellation is parked")
    system.redrive(lambda e: e.model_copy(update={"data": e.data | {"qty": 2}}))
    system.run()
    print(f"  repaired and sent again: {system.states()['order-900']}", end="")
    print(f", audit problems: {len(system.audit())}")
    system.close()

    print("\n5. Killed between the effect and the acknowledgement")
    for point in CRASH_POINTS:
        with tempfile.TemporaryDirectory() as other:
            print(f"  {crash_and_recover(Path(other), point)}")

    print("\n6. The same replay without inbox, sequence or idempotency keys")
    with tempfile.TemporaryDirectory() as other:
        print(f"  {unsafe_replay(Path(other), 1, 31)}")

    print("\n7. A shop imports 300 jobs, two small shops send 45 each (simulated, 4 workers)")
    show_schedule(300, 45, 4)


def crash_and_recover(folder: Path, point: str) -> str:
    """A separate process does the work and is killed. Then we reopen what it left behind."""
    command = [sys.executable, "-m", "w31_event_processor", "worker", "--folder", str(folder)]
    child = subprocess.run(  # noqa: S603 - our own module with fixed arguments
        [*command, "--crash-at", point], cwd=Path(__file__).resolve().parent.parent, check=False
    )
    system = System(folder)
    calls = system.provider.calls()
    system.run()
    moves = system.provider.db.execute("SELECT count(*) FROM moves").fetchone()[0]
    extra = system.provider.calls() - moves
    declined = system.provider.db.execute(
        "SELECT count(DISTINCT key) FROM calls WHERE key NOT IN (SELECT key FROM moves)"
    ).fetchone()[0]
    line = (
        f"{point:24}exit {child.returncode}, {calls} payment calls before,"
        f" {extra - declined} repeated after, audit problems: {len(system.audit())}"
    )
    system.close()
    return line


def unsafe_replay(folder: Path, copies: int, seed: int) -> str:
    system = System(folder, safe=False)
    system.publish(storefront_events(24))
    system.run()
    clean = len(system.audit())
    sent = system.replay(copies, seed)
    try:
        system.run()
    except RuntimeError:
        return "never settles"
    problems = system.audit()
    charged = sum("charged" in p for p in problems)
    system.close()
    return (
        f"{sent} events again: {clean} problems before, {len(problems)} after,"
        f" {charged} customers charged more than once"
    )


def show_schedule(big: int, small: int, workers: int) -> None:
    print(f"  {'rule':16}{'small: median wait':>20}{'worst':>8}{'big: median':>14}{'worst':>8}")
    rules = {"first come": FirstCome(), "fair by shop": FairByShop(cap=max(1, workers - 1))}
    for name, queue in rules.items():
        waits = simulate(workload(big, small), queue, workers)
        cells = [(w[len(w) // 2], w[-1]) for w in (waits["small"], waits["big"])]
        print(
            f"  {name:16}{cells[0][0]:>18.1f} s{cells[0][1]:>6.1f} s"
            f"{cells[1][0]:>12.1f} s{cells[1][1]:>6.1f} s"
        )


def worker(args: argparse.Namespace, _: Path) -> None:
    seen = Counter[str]()

    def crash(point: str) -> None:
        seen[point] += 1
        if point == args.crash_at and seen[point] == args.after:
            os._exit(9)  # no cleanup, no rollback, nothing flushed by us

    system = System(Path(args.folder), crash)
    system.publish(storefront_events(24))
    system.run()


def crash(args: argparse.Namespace, folder: Path) -> None:
    print(crash_and_recover(folder, args.at))


def replay(args: argparse.Namespace, folder: Path) -> None:
    if args.unsafe:
        print(unsafe_replay(folder, args.copies, args.seed))
        return
    # Disorder from the start: every storefront event twice, shuffled, and careless relays too.
    system = System(folder, chaos=random.Random(args.seed))
    events = storefront_events(args.orders) * 2
    random.Random(args.seed).shuffle(events)
    system.publish(events)
    system.run()
    before = system.effects()
    sent = system.replay(args.copies, args.seed)
    system.run()
    print(f"{args.orders} orders, sent twice and shuffled: {summary(system)}")
    print(f"{sent} events replayed out of order, effects changed: {system.effects() != before}")
    for service in system.services:
        counts = ", ".join(f"{name} {n}" for name, n in service.counts.items())
        print(f"  {service.name:12}{counts}")
    print(f"audit problems: {len(system.audit())}")
    system.close()


def schedule(args: argparse.Namespace, _: Path) -> None:
    show_schedule(args.big, args.small, args.workers)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w31_event_processor", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, run: Callable[..., None], text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text)
        command.set_defaults(run=run)
        return command

    add("demo", demo, "walk through all seven parts")
    again = add("replay", replay, "publish the whole history again and compare the effects")
    again.add_argument("--orders", type=int, default=24)
    again.add_argument("--copies", type=int, default=2)
    again.add_argument("--seed", type=int, default=5)
    again.add_argument("--unsafe", action="store_true", help="switch the protections off")
    kill = add("crash", crash, "kill a worker process, then recover")
    kill.add_argument("--at", choices=CRASH_POINTS, default=CRASH_POINTS[0])
    fair = add("schedule", schedule, "compare first come with fair by shop (simulated)")
    fair.add_argument("--big", type=int, default=300)
    fair.add_argument("--small", type=int, default=45)
    fair.add_argument("--workers", type=int, default=4)
    child = add("worker", worker, "used by `crash`: process orders and stop at a chosen point")
    child.add_argument("--folder", required=True)
    child.add_argument("--crash-at", choices=CRASH_POINTS)
    child.add_argument("--after", type=int, default=5)
    args = parser.parse_args(argv)
    if any(
        isinstance(v, int) and v < 1 for k, v in vars(args).items() if k not in ("seed", "unsafe")
    ):
        parser.error("numbers must be at least 1")
    with tempfile.TemporaryDirectory() as folder:
        args.run(args, Path(folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
