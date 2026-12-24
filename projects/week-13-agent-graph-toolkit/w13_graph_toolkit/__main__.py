"""Command line entry point. Run `uv run python -m w13_graph_toolkit --help`."""

import argparse
import sys
from pathlib import Path

from .order import CycleError, checkpoints, topological_order
from .plan import Plan, PlanBuilder, PlanError, load_plan
from .route import cheapest_route, load_routes
from .scale import ladder_work, measure
from .schedule import STRATEGIES, best_schedule, critical_path, schedule
from .walk import blast_radius


def tricky_plan() -> Plan:
    """A small plan where the usual scheduling rule misses the best answer."""
    return PlanBuilder().task("a", 3).task("b", 3).task("c", 2).task("d", 2).task("e", 2).build()


def show_schedule(plan: Plan, workers: int, rule: str) -> None:
    result = schedule(plan, workers, STRATEGIES[rule])
    busy = sum(plan.minutes.values()) / (workers * result.minutes)
    print(f"{workers} worker(s), {rule} first: {result.minutes} minutes, {busy:.0%} busy")
    for worker in range(1, workers + 1):
        parts = [f"{s.start}-{s.end} {s.task}" for s in result.slots if s.worker == worker]
        print(f"  worker {worker}: {', '.join(parts) or 'idle'}")


def show_routes(limits: list[int]) -> None:
    links, start, goal = load_routes()
    for limit in limits:
        route = cheapest_route(links, start, goal, limit)
        if route is None:
            print(f"  {limit:>5} ms  no route")
        else:
            print(f"  {limit:>5} ms  cost {route.cost:>2}, {route.ms} ms: {', '.join(route.stops)}")


def demo() -> None:
    plan = load_plan()
    print("An invented report-writing plan with 12 tasks\n")
    print("1. A valid order\n   " + ", ".join(topological_order(plan)))
    broken = PlanBuilder().task("outline", 1, ["review"]).task("draft", 1, ["outline"])
    broken.task("review", 1, ["draft"]).task("publish", 1, ["review"])
    try:
        topological_order(broken.build())
    except CycleError as exc:
        print(f"2. A broken plan, explained\n   {exc}")
    path = critical_path(plan)
    print(f"3. Critical path: {path.minutes} minutes\n   " + ", ".join(path.tasks))
    print("4. Schedules with limited workers")
    for workers in (1, 2, 3, 4):
        times = [f"{n} {schedule(plan, workers, s).minutes}" for n, s in STRATEGIES.items()]
        print(f"   {workers} worker(s): " + ", ".join(times))
    tricky = tricky_plan()
    print(
        f"   Five small tasks, 2 workers: longest-chain {schedule(tricky, 2).minutes},"
        f" best possible {best_schedule(tricky, 2).minutes}"
    )
    print("5. Blast radius")
    for task in ("query sales", "outline"):
        lost = blast_radius(plan, task)
        print(f"   {task} fails: {len(lost)} later tasks blocked")
    print("6. Checkpoints no route can skip")
    print("   " + ", ".join(checkpoints(plan, "read brief", "send report")))
    print("7. Cheapest route within a time limit")
    show_routes([2000, 1000, 800])


def show_scale(sizes: list[int]) -> None:
    print("Counted steps, not seconds")
    print(f"{'tasks':>7}{'V + E':>8}{'order':>8}{'rescan':>12}{'critical':>10}{'checkpoints':>13}")
    for size in sizes:
        work = measure(size)
        print(
            f"{work.tasks:>7}{work.size:>8}{work.order:>8}{work.rescan:>12}"
            f"{work.critical:>10}{work.checkpoints:>13}"
        )
    print("\nRoute search on a ladder built to be hard")
    for rungs in (4, 8, 12):
        print(f"  {rungs:>2} rungs, {rungs * 2 + 1:>2} links: {ladder_work(rungs):>6} steps")


def sizes(value: str) -> list[int]:
    numbers = [int(x) for x in value.split(",")]
    if any(not 2 <= n <= 5000 for n in numbers):
        raise argparse.ArgumentTypeError("sizes must be between 2 and 5000")
    return numbers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w13_graph_toolkit", description=__doc__)
    parser.add_argument("--plan", type=Path, help="path to your own plan.json")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="solve seven problems on the sample plan")
    timing = commands.add_parser("schedule", help="print who does what and when")
    timing.add_argument("--workers", type=int, default=2)
    timing.add_argument("--rule", choices=STRATEGIES, default="longest-chain")
    impact = commands.add_parser("impact", help="list everything a failed task blocks")
    impact.add_argument("task")
    routes = commands.add_parser("route", help="cheapest route for each time limit")
    routes.add_argument("limits", type=lambda v: [int(x) for x in v.split(",")])
    grow = commands.add_parser("scale", help="count steps as plans grow")
    grow.add_argument("--sizes", type=sizes, default=[100, 200, 400])
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                demo()
            case "route":
                show_routes(args.limits)
            case "scale":
                show_scale(args.sizes)
            case _:
                plan = load_plan(args.plan) if args.plan else load_plan()
                if args.command == "schedule":
                    show_schedule(plan, args.workers, args.rule)
                else:
                    print("\n".join(blast_radius(plan, args.task)) or "nothing depends on it")
    except (PlanError, OSError) as exc:
        print(f"Cannot use this plan: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
