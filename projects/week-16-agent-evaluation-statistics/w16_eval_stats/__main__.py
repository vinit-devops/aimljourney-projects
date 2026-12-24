"""Command line entry point. Run `uv run python -m w16_eval_stats --help`."""

import argparse
import sys
from collections.abc import Sequence

from .agents import VERSIONS
from .backlog import build_backlog
from .cases import SIZES, build_cases
from .gate import GateReport, decide, repeat_gate
from .graders import Results, evaluate
from .judge import calibrate, judge, load_labels, mistakes
from .stats import Interval, corrected_interval, paired_bootstrap, wilson

EXIT = {"pass": 0, "block": 1, "inconclusive": 3}


def span(i: Interval, sign: bool = False) -> str:
    form = "+.1%" if sign else ".1%"
    return f"{i.estimate:{form}}  [{i.low:{form}}, {i.high:{form}}]"


def print_scores(results: Results) -> None:
    # One run per case here: repeats of the same case aren't independent evidence.
    first = [not runs[0] for runs in results.failures]
    print(f"{results.version}: share of cases passed, first run only, 95% Wilson interval")
    print(f"  {'all cases':13}{len(first):4}  {span(wilson(sum(first), len(first)))}")
    for name in SIZES:
        group = [ok for ok, s in zip(first, results.strata, strict=True) if s == name]
        print(f"  {name:13}{len(group):4}  {span(wilson(sum(group), len(group)))}")


def print_gate(name: str, report: GateReport) -> None:
    print(f"{name:11}{report.decision.upper():14}{'; '.join(report.reasons)}")
    print(f"  {'all cases':13}{span(report.overall, sign=True)}")
    for stratum, interval in report.strata.items():
        if interval.low or interval.high:
            print(f"  {stratum:13}{span(interval, sign=True)}")


def print_judge(results: Results, details: bool) -> None:
    labels = load_labels()
    c = calibrate(labels)
    print(f"Scripted judge against {c.n} human labels: does the answer say why?")
    print(f"  {'':16}{'judge yes':>10}{'judge no':>10}")
    print(f"  {'human yes':16}{c.tp:>10}{c.fn:>10}")
    print(f"  {'human no':16}{c.fp:>10}{c.tn:>10}")
    print(f"  agreement {c.agreement:.0%}, kappa {c.kappa:.2f}")
    print(f"  sensitivity {span(wilson(c.tp, c.tp + c.fn))}")
    print(f"  specificity {span(wilson(c.tn, c.tn + c.fp))}")
    if details:
        for kind, label in mistakes(labels):
            print(f"  {kind}: {label.answer}")
    runs = [case_runs[0] for case_runs in results.trajectories]
    judged = [judge(t.answer) for t in runs]
    truth = sum(t.explained for t in runs) / len(runs)
    print(f"  judge's raw rate on {len(runs)} answers  {sum(judged) / len(judged):.1%}")
    print(f"  corrected for its mistakes     {span(corrected_interval(judged, c))}")
    print(f"  true rate, known only because the answers are simulated: {truth:.1%}")


def print_backlog(results: Results) -> None:
    print(f"Backlog from {results.version}, ordered by failed runs times severity")
    for n, item in enumerate(build_backlog(results), 1):
        print(
            f"  {n}. {item.cause} ({item.stratum}): {item.runs} runs in {item.cases} cases, "
            f"weight {item.weight}, start with {item.examples[0]}"
        )


def print_trials(candidate: str, trials: int, repeats: int) -> None:
    t = repeat_gate(build_cases(), candidate, trials, repeats)
    naive, gate, unsure = (n / trials for n in (t.naive_blocks, t.gate_blocks, t.inconclusive))
    print(f"  {candidate:10} any drop blocks: {naive:4.0%}   ", end="")
    print(f"this gate blocks: {gate:4.0%}   undecided: {unsure:4.0%}")


def demo() -> None:
    cases = build_cases()
    baseline = evaluate(cases, "baseline", seed=1)
    print(f"{len(cases)} simulated cases, 3 runs each, scripted agents and judge, no model\n")
    print_scores(baseline)
    print()
    print_judge(baseline, details=False)
    print("\nGate against the baseline, change in success with intervals")
    results = {v: evaluate(cases, v, seed=2) for v in ("same", "regressed", "unsafe")}
    for name, result in results.items():
        print_gate(name, decide(baseline, result))
    regressed = results["regressed"]
    paired = paired_bootstrap(regressed.scores - baseline.scores, baseline.strata)
    a, b = (paired_bootstrap(r.scores, r.strata, seed=9) for r in (baseline, regressed))
    print(f"  width of the paired interval {paired.high - paired.low:.1%}, against ", end="")
    unpaired = ((a.high - a.low) ** 2 + (b.high - b.low) ** 2) ** 0.5
    print(f"about {unpaired:.1%} if the cases weren't matched")
    print("\nWould the gate decide the same with new luck? 60 repeated evaluations each")
    for name in ("same", "regressed"):
        print_trials(name, 60, 3)
    print()
    print_backlog(regressed)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w16_eval_stats", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="scores, judge calibration, gate and backlog")
    commands.add_parser("judge", help="calibrate the judge and show its mistakes")
    versions = sorted(set(VERSIONS) - {"baseline"})
    for name, text in {
        "gate": "compare a version with the baseline; exit 0 pass, 1 block, 3 inconclusive",
        "trials": "repeat the whole evaluation and count decisions",
        "backlog": "group the failures of a version",
    }.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("--candidate", choices=versions, default="regressed")
        command.add_argument("--repeats", type=int, default=3, help="runs per case")
        if name == "gate":
            command.add_argument("--margin", type=float, default=0.05)
        if name == "trials":
            command.add_argument("--trials", type=int, default=200)
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
        return 0
    cases = build_cases()
    if args.command == "judge":
        print_judge(evaluate(cases, "baseline", seed=1), details=True)
        return 0
    if args.repeats < 1 or getattr(args, "trials", 1) < 1:
        print("--repeats and --trials must be at least 1", file=sys.stderr)
        return 2
    if args.command == "trials":
        print(f"{args.trials} repeated evaluations, {args.repeats} runs per case, simulated")
        print_trials(args.candidate, args.trials, args.repeats)
        return 0
    result = evaluate(cases, args.candidate, seed=2, repeats=args.repeats)
    if args.command == "backlog":
        print_backlog(result)
        return 0
    baseline = evaluate(cases, "baseline", seed=1, repeats=args.repeats)
    report = decide(baseline, result, margin=args.margin)
    print_gate(args.candidate, report)
    return EXIT[report.decision]


if __name__ == "__main__":
    sys.exit(main())
