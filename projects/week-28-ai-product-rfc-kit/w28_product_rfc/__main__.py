"""Command line entry point. Run `uv run python -m w28_product_rfc --help`."""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from .acceptance import MEASURES, Outcome, Run, accept, run_cases
from .contracts import FIXTURES, Rfc, load_rfc
from .lint import lint, show
from .prototype import Assistant, load_cases
from .render import render

CONFIDENCE = 0.3


def runs_at(confidence: float) -> list[Run]:
    contracts, cases = load_cases()
    return run_cases(Assistant(contracts, confidence), contracts, cases)


def short(name: str, limit: int = 22) -> str:
    return name if len(name) <= limit else name[: limit - 3] + "..."


def show_lint(rfc: Rfc) -> bool:
    problems = lint(rfc)
    for p in problems:
        print(f"  {p.rule:14}{short(p.where):24}{p.message}")
    verdict = "ready for review" if not problems else f"rejected, {len(problems)} problems"
    print(f"  {rfc.title}: {verdict}")
    return not problems


def show_outcomes(rfc: Rfc, outcomes: list[Outcome]) -> bool:
    units = {m.id: m.unit for m in rfc.metrics}
    for o in outcomes:
        unit = units.get(o.metric, "")
        value = "no measure" if o.value is None else show(o.value, unit)
        limit = f"{o.op} {show(o.target, unit)}"
        state = "pass" if o.passed else "FAIL"
        print(f"  {state}  {o.requirement:5}{o.metric:20}{value:>10}  needs {limit}")
    return all(o.passed for o in outcomes)


def show_sweep(rfc: Rfc, limits: list[float]) -> None:
    print("  confidence   correct     wrong  handed over  tests failed")
    for limit in limits:
        runs = runs_at(limit)
        shares = [MEASURES[m](runs) for m in ("correct", "wrong", "handed_over")]
        failed = [o.requirement for o in accept(rfc, runs) if not o.passed]
        numbers = "".join(f"{s:>10.1%}" for s in shares)
        print(f"  {limit:10.2f}{numbers}     {', '.join(failed) or 'none'}")


def demo() -> None:
    weak, good = (load_rfc(FIXTURES / f"rfc-{n}.json") for n in ("weak", "good"))
    print("First draft")
    show_lint(weak)
    print("\nIts own acceptance tests, run on the prototype")
    show_outcomes(weak, accept(weak, runs_at(CONFIDENCE)))
    print("\nRewritten")
    show_lint(good)
    print("\nAcceptance tests on 40 invented questions, rule-based prototype")
    runs = runs_at(CONFIDENCE)
    show_outcomes(good, accept(good, runs))
    for r in runs:
        if r.verdict == "wrong":
            print(f"  wrong: '{r.case.text}' read as {r.reply.topic}")
    print("\nHow sure must it be before it answers?")
    show_sweep(good, [0.0, 0.15, 0.3, 0.45, 0.6])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w28_product_rfc", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="lint two drafts, then test the prototype")
    for name, text in {
        "lint": "find gaps in an RFC file",
        "accept": "run the RFC's acceptance tests on the prototype",
        "render": "print the RFC as Markdown",
    }.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("rfc", type=Path, nargs="?", default=FIXTURES / "rfc-good.json")
        command.add_argument("--confidence", type=float, default=CONFIDENCE)
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
        return 0
    try:
        rfc = load_rfc(args.rfc)
    except (OSError, ValidationError) as exc:
        print(f"Cannot read this RFC: {exc}", file=sys.stderr)
        return 2
    if args.command == "lint":
        return 0 if show_lint(rfc) else 1
    outcomes = accept(rfc, runs_at(args.confidence))
    if args.command == "accept":
        return 0 if show_outcomes(rfc, outcomes) else 1
    print(render(rfc, outcomes), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
