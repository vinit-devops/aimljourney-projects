"""Command line entry point. Run `uv run python -m w22_eks_operations --help`."""

import argparse
import sys

from .access import load_account, load_cases, trace
from .cluster import Incident, Plan, Report, simulate
from .rollout import Limits, Record, load_profiles, roll_out

INCIDENTS: tuple[Incident, ...] = ("pod-crash", "node-loss", "drain")


def print_access(details: bool = False) -> bool:
    account = load_account()
    print(f"{'Request':26}{'Result':9}{'Stopped at':12}Reason")
    surprises = 0
    for case in load_cases():
        steps = trace(account, case)
        last = steps[-1]
        surprises += last.passed != case.intended
        stopped = "-" if last.passed else last.name
        print(f"{case.id:26}{'allow' if last.passed else 'deny':9}{stopped:12}{last.reason}")
        for step in steps[:-1] if details else []:
            print(f"{'':26}  {step.name}: {step.reason}")
    print(f"Differs from what the team intended: {surprises}")
    return surprises == 0


def print_rollout(records: list[Record], version: str) -> None:
    end = records[-1]
    if end.action == "promote":
        print(f"  {version:14}released to 100% after {len(records)} windows")
        return
    where = f"{end.percent}% traffic, window {len(records)}"
    print(f"  {version:14}rolled back at {where}: {end.reason}")


def print_incident(name: str, report: Report, full: bool = True) -> None:
    state = "recovered" if report.finished else "NOT recovered"
    print(f"{name}: {state}, lowest serving {report.lowest_serving}, ", end="")
    print(f"{report.short_seconds} s below the target")
    for line in report.log if full else ():
        print("  " + line)


def demo() -> None:
    print("Access to model files\n")
    print_access()
    print("\nCanary rollouts (simulated traffic, 8,000 requests per window)\n")
    profiles = load_profiles()
    for version, profile in profiles.items():
        if version != "stable":
            print_rollout(roll_out(profile, profiles["stable"]), version)
    print("\nFailures (simulated cluster, 4 replicas, at least 3 wanted)\n")
    for incident in INCIDENTS:
        print_incident(incident, simulate(incident))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w22_eks_operations", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="check access, rollouts and recovery")
    commands.add_parser("access", help="show every step of every access decision")
    release = commands.add_parser("rollout", help="show each window of one rollout")
    release.add_argument("version", choices=[v for v in load_profiles() if v != "stable"])
    release.add_argument("--bake", type=int, default=2, help="passing windows needed per step")
    release.add_argument("--requests", type=int, default=8000, help="requests per window")
    release.add_argument("--p95-ratio", type=float, default=1.25)
    fail = commands.add_parser("incident", help="replay one failure with your own plan")
    fail.add_argument("kind", choices=INCIDENTS)
    fail.add_argument("--replicas", type=int, default=4)
    fail.add_argument("--nodes", type=int, default=3)
    fail.add_argument("--min-available", type=int, default=3)
    fail.add_argument("--eviction-seconds", type=int, default=300)
    args = parser.parse_args(argv)

    if args.command == "demo":
        demo()
    elif args.command == "access":
        return 0 if print_access(details=True) else 1
    elif args.command == "rollout":
        if args.bake < 1 or args.requests < 20:
            parser.error("--bake must be at least 1 and --requests at least 20")
        profiles = load_profiles()
        limits = Limits(max_p95_ratio=args.p95_ratio)
        records = roll_out(
            profiles[args.version], profiles["stable"], limits, args.requests, args.bake
        )
        print(f"{'Traffic':>7}{'Requests':>10}{'Errors':>8}{'p95 ms':>8}{'GPU mem':>9}  Decision")
        for r in records:
            w = r.window
            print(
                f"{r.percent:>6}%{w.requests:>10}{w.error_rate:>8.1%}{w.p95_ms:>8.0f}"
                f"{w.gpu_memory:>9.0%}  {r.action}: {r.reason}"
            )
    else:
        if min(args.replicas, args.nodes) < 1 or args.min_available < 0:
            parser.error("replicas and nodes must be positive")
        plan = Plan(
            replicas=args.replicas,
            nodes=args.nodes,
            min_available=args.min_available,
            eviction_ticks=max(1, args.eviction_seconds // 30),
        )
        print_incident(args.kind, simulate(args.kind, plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
