"""Command line entry point. Run `uv run python -m w34_event_stream --help`."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .agent import run_agent
from .app import create_app
from .client import follow
from .experiments import flaky, new_run, seam, slow_reader
from .schema import CURRENT, StepFinished, StepFinishedV1, breaking_changes

OLD = Path(__file__).parent.parent / "fixtures/old_events.json"


async def print_seam(burst: int) -> None:
    print(f"{burst} events arrive while a reader is joining")
    print(f"  {'order of work':24}{'received':>9}{'lost':>6}{'repeated':>10}")
    for row in await seam(burst):
        print(f"  {row.order:24}{len(row.ids):>9}{row.lost:>6}{row.repeated:>10}")


async def print_flaky(events: int, drop_every: int) -> None:
    result = await flaky(events, drop_every)
    print(f"{events} events, connection cut after every {drop_every}")
    print(f"  connections {result.connections}, received {len(result.ids)}, ", end="")
    print(f"gaps {result.gaps()}, duplicates {result.duplicates()}")


async def print_slow(burst: int, queue: int) -> None:
    result = await slow_reader(burst, queue)
    print(f"a stalled reader, {burst} events in a burst, queue of {queue}")
    print(f"  received before the server let go: {result.before_cut}")
    print(f"  told to reconnect: {'yes' if result.lagged else 'no'}")
    print(f"  after reconnecting: received {len(result.after.ids)}, ", end="")
    print(f"gaps {result.after.gaps()}, duplicates {result.after.duplicates()}")


async def demo() -> None:
    print("Agent event stream. The agent is a script, the HTTP app and the log are real.\n")
    print("1. A reader loses the connection after every 3 events")
    service = new_run()
    app = create_app(service)
    await run_agent(service.store, service.broker, "run-1", "Refund order A-1042")
    seen = await follow(app, "run-1", "demo-amina", drop_after=3)
    for number, kind, data in zip(seen.ids, seen.kinds, seen.data, strict=True):
        text = data["data"].get("summary") or data["data"].get("name") or data["data"].get("goal")
        print(f"  {number}  {kind:14} {text}")
    print(f"  connections {seen.connections}, gaps {seen.gaps()}, duplicates {seen.duplicates()}")

    print("\n2. ", end="")
    await print_seam(5)
    print("\n3. ", end="")
    await print_slow(40, 8)

    print("\n4. The log was trimmed to its last 2 events")
    service.store.trim("run-1", keep=2)
    late = await follow(app, "run-1", "demo-amina")
    print(f"  {late.kinds[0]} with snapshot {json.dumps(late.data[0])}")

    print("\n5. Old rows, new readers, old readers")
    print(
        f"  step.finished v1 to v2 breaks readers: {breaking_changes(StepFinishedV1, StepFinished)}"
    )
    old = new_run()
    for row in json.loads(OLD.read_text()):
        old.store.import_raw("run-1", **row)
    for version in (2, 1):
        seen = await follow(create_app(old), "run-1", "demo-amina", version=version)
        print(f"  client v{version}, event 2: {json.dumps(seen.data[1]['data'])}")

    print("\n6. Ben may not read Amina's run, and the audit trail knows he tried")
    denied = await follow(app, "run-1", "demo-ben")
    print(f"  events Ben received: {len(denied.kinds)}")
    for row in service.store.audit_rows("run-1"):
        if row["action"] != "stream.read" or row["outcome"] != "allowed":
            detail = json.dumps(row["detail"])
            print(f"  {row['actor']:6} {row['action']:14} {row['outcome']:8} {detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w34_event_stream", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="walk through reconnects, lag, versions and access")
    join = commands.add_parser("seam", help="join a run while events are arriving")
    join.add_argument("--burst", type=int, default=5)
    cuts = commands.add_parser("flaky", help="cut the connection again and again")
    cuts.add_argument("--events", type=int, default=200)
    cuts.add_argument("--drop-every", type=int, default=7)
    lag = commands.add_parser("slow", help="stall one reader during a burst")
    lag.add_argument("--burst", type=int, default=40)
    lag.add_argument("--queue", type=int, default=8)
    commands.add_parser("schema", help="print the current event schemas")
    args = parser.parse_args(argv)
    if any(getattr(args, name, 1) < 1 for name in ("burst", "events", "drop_every", "queue")):
        print("sizes must be at least 1", file=sys.stderr)
        return 2
    if args.command == "demo":
        asyncio.run(demo())
    elif args.command == "seam":
        asyncio.run(print_seam(args.burst))
    elif args.command == "flaky":
        asyncio.run(print_flaky(args.events, args.drop_every))
    elif args.command == "slow":
        asyncio.run(print_slow(args.burst, args.queue))
    else:
        schemas = {f"{k} v{v}": m.model_json_schema() for k, (v, m) in CURRENT.items()}
        print(json.dumps(schemas, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
