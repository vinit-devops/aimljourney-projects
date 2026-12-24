"""Command line entry point. Run `uv run python -m w01_decision_kit --help`."""

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .contracts import (
    Brief,
    Decision,
    Question,
    load_assumptions,
    load_brief,
    load_questions,
)
from .decide import decide, sensitivity
from .documents import adr, c4_container
from .patterns import NEEDS


def print_table(decision: Decision) -> None:
    names = [e.measurement.pattern for e in decision.evaluations]
    print(f"{'Requirement':24}{'Target':>12}" + "".join(f"{n:>14}" for n in names))
    for row in zip(*(e.requirements for e in decision.evaluations), strict=True):
        cells = "".join(f"{r.actual + (' ok' if r.passed else ' NO'):>14}" for r in row)
        print(f"{row[0].requirement:24}{row[0].target:>12}{cells}")


def demo(brief: Brief, questions: list[Question]) -> None:
    assumptions = load_assumptions()
    decision = decide(brief, questions, assumptions)
    print(f"{brief.product}: {len(questions)} questions, simulated from planning assumptions\n")
    print_table(decision)
    print(f"\nChosen: {decision.chosen or 'none'}. {decision.reason}\n")
    print("Does the choice survive a change?")
    for row in sensitivity(brief, questions, assumptions):
        print(f"  {row.change:40}{row.chosen}")


def parse_needs(value: str) -> set[str]:
    needs = set(value.split(","))
    if unknown := needs - set(NEEDS):
        raise argparse.ArgumentTypeError(f"unknown question types: {', '.join(sorted(unknown))}")
    return needs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w01_decision_kit", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in {
        "demo": "compare the three patterns and test the decision",
        "adr": "print the architecture decision record",
        "diagram": "print a C4 container diagram as Mermaid",
        "schema": "print the JSON Schema of the decision report",
    }.items():
        command = commands.add_parser(name, help=text)
        if name != "schema":
            command.add_argument("--brief", type=Path, help="path to your own brief.json")
            command.add_argument("--needs", type=parse_needs, help="for example general,policy")
    args = parser.parse_args(argv)

    if args.command == "schema":
        print(json.dumps(Decision.model_json_schema(), indent=2))
        return 0
    try:
        brief = load_brief(args.brief) if args.brief else load_brief()
    except (OSError, ValidationError) as exc:
        print(f"Cannot use this brief: {exc}", file=sys.stderr)
        return 2
    questions = [q for q in load_questions() if not args.needs or q.need in args.needs]
    if args.command == "demo":
        demo(brief, questions)
        return 0
    decision = decide(brief, questions, load_assumptions())
    if args.command == "adr":
        print(adr(brief, decision), end="")
        return 0
    if decision.chosen is None:
        print(decision.reason, file=sys.stderr)
        return 1
    print(c4_container(brief, decision.chosen), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
