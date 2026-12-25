"""Command line entry point. Run `uv run python -m w32_reliability --help`."""

import argparse
import sys
from collections.abc import Callable
from dataclasses import replace

from .assistant import NAIVE, PROTECTED, SWITCHES, Policy
from .dependency import Fault
from .lab import EXPERIMENTS, SECONDS, TARGET, Experiment, Report, run


def bar(values: list[float]) -> str:
    return " ".join(f"{v * 100:3.0f}" for v in values)


def ended(report: Report, experiment: Experiment) -> str:
    if not experiment.end:
        return "-"
    after = report.recovery(experiment.end)
    return "never" if after is None else f"{after:.0f} s"


def table(names: list[str], seed: int) -> dict[tuple[str, str], Report]:
    print(f"  {'':16}{'':11}{'good':>6}{'handoff':>9}{'wrong':>7}{'failed':>8}{'leaks':>7}", end="")
    print(f"{'recovers after':>16}")
    reports = {}
    for name in names:
        for label, policy in (("bare", NAIVE), ("protected", PROTECTED)):
            experiment = EXPERIMENTS[name]
            report = reports[name, label] = run(experiment, policy, seed)
            cells = [report.share(v) for v in ("good", "handoff", "wrong", "failed")]
            print(
                f"  {name if label == 'bare' else '':16}{label:11}{cells[0]:>6.0%}{cells[1]:>9.0%}"
                f"{cells[2]:>7.0%}{cells[3]:>8.0%}{report.leaks:>7}{ended(report, experiment):>16}"
            )
    return reports


def demo(args: argparse.Namespace) -> None:
    print("A shared support assistant with three tenants, simulated on a virtual clock.")
    print(f"{SECONDS:.0f} virtual seconds per run. Services, traffic and model are stand-ins.\n")
    print("1. Seven experiments, each without and with protection")
    reports = table(list(EXPERIMENTS), args.seed)
    bare, safe = reports["slow-model", "bare"], reports["slow-model", "protected"]
    print("\n2. The retry storm: the model is 6 times slower from second 30 to 50")
    print("  good answers in % for each 10 seconds of arrivals")
    print(f"  {'bare':11}{bar(bare.timeline())}")
    print(f"  {'protected':11}{bar(safe.timeline())}")
    for label, report in (("bare", bare), ("protected", safe)):
        print(
            f"  {label:11}{report.calls['model']} model calls for {len(report.results)} tasks,"
            f" {report.wasted['model']} answers nobody was waiting for"
        )
    print("\n3. One tenant sends 5 times its traffic from second 30 to 60")
    print(f"  {'good during the burst':24}{'big':>6}{'quiet-a':>10}{'quiet-b':>10}")
    for label in ("bare", "protected"):
        report = reports["tenant-burst", label]
        cells = [report.share("good", 30, 60, t) for t in ("big", "quiet-a", "quiet-b")]
        print(f"  {label:24}{cells[0]:>6.0%}{cells[1]:>10.0%}{cells[2]:>10.0%}")
    print(f"\n4. Error budget (target {TARGET:.0%} good tasks)")
    for name in ("calm", "slow-model", "broken-tool"):
        report = reports[name, "protected"]
        print(
            f"  {name:16}burn rate {report.burn_rate(30, 50):4.1f} during seconds 30 to 50", end=""
        )
        print(f", {report.burn_rate():4.1f} over the whole run")


def experiment(args: argparse.Namespace) -> None:
    chosen = EXPERIMENTS[args.name]
    print(f"Hypothesis: {chosen.hypothesis}\n")
    reports = table([args.name], args.seed)
    print("\n  good answers in % for each 10 seconds of arrivals")
    for label in ("bare", "protected"):
        print(f"  {label:11}{bar(reports[args.name, label].timeline())}")


def ablate(args: argparse.Namespace) -> None:
    chosen = EXPERIMENTS[args.name]
    print(f"{args.name}: good answers in % (simulated)")
    print(f"  {'':12}{'all but this one':>22}{'only this one':>22}")
    print(f"  {'':12}{'everyone':>12}{'quiet':>10}{'everyone':>12}{'quiet':>10}")

    def cells(policy: Policy) -> str:
        report = run(chosen, policy, args.seed)
        quiet = [r for r in report.results if r.task.tenant != "big"]
        share = sum(r.verdict == "good" for r in quiet) / len(quiet)
        return f"{report.share('good'):>12.0%}{share:>10.0%}"

    for name in SWITCHES:
        without = replace(PROTECTED, **{name: getattr(NAIVE, name)})
        alone = replace(NAIVE, **{name: getattr(PROTECTED, name)})
        print(f"  {name:12}{cells(without)}{cells(alone)}")
    print(f"\n  {'all on':12}{cells(PROTECTED)}\n  {'all off':12}{cells(NAIVE)}")


def storm(args: argparse.Namespace) -> None:
    fault = Fault("model", "slow", 30, 30 + args.seconds, args.factor)
    chosen = Experiment("custom", "", (fault,))
    print(f"Model {args.factor:g} times slower for {args.seconds:g} s (simulated)")
    print("  good answers in % for each 10 seconds of arrivals, then recovery")
    for label, policy in (("bare", NAIVE), ("protected", PROTECTED)):
        report = run(chosen, policy, args.seed)
        print(f"  {label:11}{bar(report.timeline())}   {ended(report, chosen)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w32_reliability", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, run_: Callable[..., None], text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text)
        command.set_defaults(run=run_)
        command.add_argument("--seed", type=int, default=32)
        return command

    add("demo", demo, "run every experiment with and without protection")
    for name, run_, text in (
        ("experiment", experiment, "run one experiment"),
        ("ablate", ablate, "switch off one protection at a time"),
    ):
        add(name, run_, text).add_argument(
            "--name", choices=sorted(EXPERIMENTS), default="slow-model"
        )
    custom = add("storm", storm, "choose how slow the model gets and for how long")
    custom.add_argument("--factor", type=float, default=6)
    custom.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args(argv)
    if args.command == "storm" and not (args.factor >= 1 and 0 < args.seconds <= 60):
        parser.error("--factor must be at least 1 and --seconds between 0 and 60")
    args.run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
