"""Command line entry point. Run `uv run python -m w24_hardening --help`."""

import argparse
import sys
from pathlib import Path

from .dashboard import as_html, as_text
from .gate import Budget, Limits, Verdict, budget, check, load_days
from .load import measure, profile
from .quality import detection_rate
from .recovery import drill
from .service import load_releases, start

CURRENT = "v1"


def judge_all(remaining: Budget) -> list[Verdict]:
    releases = load_releases()
    return [check(r, releases[CURRENT], remaining) for v, r in releases.items() if v != CURRENT]


def show_budget(remaining: Budget) -> None:
    print(
        f"Error budget: {remaining.used:,} of {remaining.allowed:,.0f} allowed failures used, "
        f"{max(0.0, remaining.left):.0%} left (target {remaining.target:.1%})"
    )


def demo() -> None:
    days = load_days()
    remaining = budget(days)
    verdicts = judge_all(remaining)
    print("Every candidate against v1: 130 questions, 18 attacks, simulated load, restore drill\n")
    print(as_text(verdicts))
    print("\nWhy")
    for v in verdicts:
        for suite, detail in v.reasons:
            print(f"  {v.release.version:18}{suite}: {detail}")
        for warning in v.warnings:
            print(f"  {v.release.version:18}warning: {warning}")
    print()
    show_budget(remaining)
    print("\nAfter an outage with 3,000 more failed requests")
    spent = budget(days, extra_failures=3000)
    show_budget(spent)
    releases = load_releases()
    for version in ("v2-synonyms", "v2-retry-fix"):
        verdict = check(releases[version], releases[CURRENT], spent)
        print(f"  {version}: {'ship' if verdict.shipped else verdict.reasons[0][1]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w24_hardening", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the gate on every candidate")
    names = list(load_releases())
    gate = commands.add_parser("gate", help="gate one release; exit status 1 means blocked")
    gate.add_argument("version", choices=names)
    gate.add_argument("--rps", type=float, default=100, help="simulated requests per second")
    timing = commands.add_parser("load", help="measure real time on this machine")
    timing.add_argument("--requests", type=int, default=2000)
    prof = commands.add_parser("profile", help="profile one release")
    prof.add_argument("version", choices=names)
    power = commands.add_parser("power", help="how often would a test set notice a regression?")
    power.add_argument("--broken", type=float, default=0.06, help="share of cases made worse")
    power.add_argument("--fixed", type=float, default=0.02, help="share of cases made better")
    power.add_argument("--cases", type=int, nargs="+", default=[50, 130, 300, 600])
    restore = commands.add_parser("recovery", help="run a restore drill")
    restore.add_argument("--backup-every", type=int, default=15)
    restore.add_argument("--crash-at", type=int, default=52)
    board = commands.add_parser("dashboard", help="print the dashboard as HTML, or save it")
    board.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    releases = load_releases()

    try:
        if args.command == "demo":
            demo()
        elif args.command == "gate":
            limits = Limits(requests_per_second=args.rps)
            remaining = budget(load_days())
            verdict = check(releases[args.version], releases[CURRENT], remaining, limits)
            print(as_text([verdict]))
            for suite, detail in verdict.reasons:
                print(f"{suite}: {detail}")
            return 0 if verdict.shipped else 1
        elif args.command == "load":
            print("Real wall-clock time, one request at a time. Yours will differ.")
            for version in (CURRENT, "v2-slow"):
                t = measure(start(releases[version]), args.requests)
                print(f"  {version:10} p50 {t.p50_ms:.4f} ms   p95 {t.p95_ms:.4f} ms")
        elif args.command == "profile":
            print(profile(start(releases[args.version])))
        elif args.command == "power":
            print(f"{args.broken:.0%} of cases broken, {args.fixed:.0%} fixed. Simulated.")
            for count in args.cases:
                rate = detection_rate(count, args.broken, args.fixed)
                print(f"  {count:>5} cases: noticed in {rate:.0%} of runs")
        elif args.command == "recovery":
            result = drill(releases[CURRENT], args.backup_every, args.crash_at)
            print(f"Backup every {args.backup_every} min, crash at minute {args.crash_at}")
            print(f"  lost writes {result.lost_writes}, RPO {result.rpo_minutes} min", end="")
            print(f", RTO {result.rto_minutes} min (assumed step times)")
            print(f"  problems: {', '.join(result.problems) or 'none'}")
        else:
            page = as_html(judge_all(budget(load_days())))
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(page)
            else:
                print(page, end="")
    except ValueError as exc:
        print(f"Cannot run this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
