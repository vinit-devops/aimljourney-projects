"""Command line entry point. Run `uv run python -m w19_observability --help`."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .detect import Monitor, watch
from .report import as_html, as_text, percentile, review
from .simulate import World
from .tracing import Span, Tracer
from .workers import run_tickets, tree

TICKETS = {"T1": "acme", "T2": "globex"}


def show_traces(keep_headers: bool) -> None:
    spans, pids = run_tickets(TICKETS, keep_headers)
    for line in tree(spans):
        print(f"  {line}")
    traces = len({s.trace_id for s in spans})
    print(f"  {len(TICKETS)} tickets, {traces} traces, {len(spans)} spans, ", end="")
    print("real worker processes" if pids else "no worker answered")


def show_redaction() -> None:
    kept: list[Span] = []
    given = {
        "enduser.id": "ana@example.com",
        "gen_ai.input.messages": "My card ends in 1234",
        "gen_ai.tool.name": "mail to bo@example.com",
    }
    Tracer(kept.append).record("chat", 0, 1, attributes=dict(given))
    for name, value in given.items():
        print(f"  {name:23}{value:24}-> {kept[0].attributes.get(name, 'dropped')}")


def queue_table(workers: int) -> None:
    """Raise the load step by step, without faults, and watch the wait."""
    print(f"Simulated, {workers} workers, about 13 s of work per job, 10 hours each")
    print(f"  {'jobs/min':>9}{'load':>7}{'median wait':>13}{'p95 wait':>10}{'oldest seen':>13}")
    for load in (0.5, 0.7, 0.8, 0.9, 0.95, 1.05):
        rate = load * workers * 60 / 13.0
        world = World(workers=workers, per_minute=rate, faults={})
        for _ in range(600):
            world.minute()
        waits = [float(r.attributes["queue.wait_s"]) for r in world.finished("run")]
        middle, high = percentile(waits, 0.5), percentile(waits, 0.95)
        print(f"  {rate:9.1f}{load:7.0%}{middle:11.0f} s{high:8.0f} s{max(world.ages):11.0f} s")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w19_observability", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="one trace across processes, then four incidents")
    trace = commands.add_parser("trace", help="follow two tickets through a real queue")
    trace.add_argument("--drop-headers", action="store_true", help="send jobs without context")
    incidents = commands.add_parser("incidents", help="simulate three hours with four faults")
    incidents.add_argument("--burn", type=float, default=3.0, help="burn rate that raises an alert")
    incidents.add_argument("--max-age", type=float, default=90.0, help="queue age limit, seconds")
    incidents.add_argument("--no-response", action="store_true", help="nobody applies a fix")
    incidents.add_argument("--seed", type=int, default=19, help="other traffic, same faults")
    incidents.add_argument("--html", type=Path, help="also write the dashboard to this file")
    queue = commands.add_parser("queue", help="show how waiting grows with load")
    queue.add_argument("--workers", type=int, default=5)
    args = parser.parse_args(argv)

    if args.command == "trace":
        show_traces(not args.drop_headers)
        return 0
    if args.command == "queue":
        if args.workers < 1:
            print("--workers must be at least 1", file=sys.stderr)
            return 2
        queue_table(args.workers)
        return 0
    world = World(seed=getattr(args, "seed", 19))
    if args.command == "demo":
        print("One trace through async tasks, a real queue and worker processes")
        show_traces(keep_headers=True)
        print("\nWhat the exporter keeps")
        show_redaction()
        print("\nThree simulated hours: invented traffic, faults, times and prices\n")
        monitor = Monitor(world)
    else:
        monitor = Monitor(world, args.max_age, args.burn, not args.no_response)
    watch(world, monitor)
    print(as_text(monitor))
    print("\nReview against the injected faults")
    for line in review(monitor):
        print(f"  {line}")
    if args.command == "incidents" and args.html:
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(as_html(monitor))
        print(f"\nDashboard written to {args.html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
