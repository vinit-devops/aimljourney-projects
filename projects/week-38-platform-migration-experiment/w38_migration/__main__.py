"""Command line entry point. Run `uv run python -m w38_migration --help`."""

import argparse
import sys
from collections import Counter

from . import compat, router_v1, router_v2
from .documents import Evidence, adrs, load_case, rfc, roi
from .learning import review_ideas
from .rollout import Canary, canary, shadow
from .semver import check_release, compare, required_bump
from .sequential import false_alarms
from .traffic import VARIANTS, control, tickets


def print_canary(name: str, run: Canary) -> None:
    print(f"  {name}: {run.decision} after {run.seen} tickets, {run.on_new} on the new version")
    print(f"    because {run.reason}")
    for group, difference in (("all", run.all_tickets), ("safety", run.safety)):
        low, high = difference.interval()
        print(f"    wrong queue, {group:6} {difference.mean:+7.1%}  [{low:+.1%}, {high:+.1%}]")


def evidence(count: int, seed: int) -> Evidence:
    traffic, case = tickets(count, seed), load_case()
    return Evidence(
        compare(router_v1, router_v2),
        canary(control, VARIANTS["good"], traffic),
        canary(control, VARIANTS["harmful"], traffic),
        review_ideas(tickets(4000, seed + 1), case.misroute_cost, case.triage_cost),
        case,
    )


def print_peeking(looks: int, runs: int) -> None:
    row = false_alarms(looks, 200, runs, 0.25, seed=3)
    print(f"  {looks:>3} looks: ordinary interval {row.fixed:>4.0%}, ", end="")
    print(f"sequential interval {row.sequential:>4.0%}")


def demo() -> None:
    print("Tickets are invented and their right answers come from the generator.\n")
    print("1. What does the interface change require?")
    for name, new in (("router_v2", router_v2), ("compat", compat)):
        findings = compare(router_v1, new)
        fine = check_release(router_v1, new, router_v1.VERSION, new.VERSION)
        print(f"  1.4.0 to {name} {new.VERSION}: needs {required_bump(findings)}, ", end="")
        print("number is honest" if fine else "number is wrong")
        for finding in findings:
            print(f"    {finding.bump}: {finding.text}")

    print("\n2. Shadow: both versions answer, only version 1 is used")
    for name, router in VARIANTS.items():
        result = shadow(control, router, tickets(3000, 40))
        parts = [f"{queue} {n / total:.0%}" for queue, (n, total) in result.differ.items()]
        print(f"  {name:8} crashes {result.crashes}, answers that differ: {', '.join(parts)}")

    print("\n3. Two identical versions. How often does someone who keeps looking see a difference?")
    for looks in (1, 5, 40):
        print_peeking(looks, 500)

    print("\n4. Canary")
    found = evidence(120_000, 38)
    print_canary("harmful", found.harmful)
    print_canary("good", found.good)

    print("\n5. Policy ideas from feedback, saving for each ticket")
    print(f"  {'':28}{'seen tickets':>13}{'held out':>10}{'lower limit':>13}")
    for idea in found.ideas:
        print(
            f"  {idea.name:28}{idea.seen_saving:>13.3f}{idea.saving:>10.3f}{idea.low:>13.3f}",
            end="",
        )
        print("  accept" if idea.accepted else "  refuse")

    likely = roi(found.case, -found.good.all_tickets.mean)
    print(f"\n6. Example business case: costs {likely.cost:,.0f}, ", end="")
    print(f"gains {likely.monthly:,.0f} a month")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w38_migration", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="walk through the whole migration")
    run = commands.add_parser("canary", help="roll out one variant")
    run.add_argument("--variant", choices=list(VARIANTS), default="good")
    run.add_argument("--tickets", type=int, default=120_000)
    run.add_argument("--seed", type=int, default=38)
    run.add_argument("--repeat", type=int, default=1, help="use this many seeds in a row")
    peek = commands.add_parser("peek", help="count false alarms for several numbers of looks")
    peek.add_argument("--looks", default="1,5,40")
    peek.add_argument("--runs", type=int, default=500)
    commands.add_parser("rfc", help="print the migration RFC")
    commands.add_parser("adrs", help="print three decision records")
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
    elif args.command == "canary":
        if args.tickets < 1 or args.repeat < 1:
            print("need at least 1 ticket and 1 run", file=sys.stderr)
            return 2
        ends = Counter[str]()
        for seed in range(args.seed, args.seed + args.repeat):
            run = canary(control, VARIANTS[args.variant], tickets(args.tickets, seed))
            print_canary(f"{args.variant}, seed {seed}", run)
            ends[run.decision] += 1
        if args.repeat > 1:
            print("  " + ", ".join(f"{name} {n}" for name, n in sorted(ends.items())))
    elif args.command == "peek":
        looks = [int(value) for value in args.looks.split(",")]
        if min(looks) < 1 or max(looks) > 100 or not 1 <= args.runs <= 1000:
            print("need 1 to 100 looks and 1 to 1000 runs", file=sys.stderr)
            return 2
        for number in looks:
            print_peeking(number, args.runs)
    elif args.command == "rfc":
        print(rfc(evidence(120_000, 38)), end="")
    else:
        print("\n".join(adrs(evidence(120_000, 38))), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
