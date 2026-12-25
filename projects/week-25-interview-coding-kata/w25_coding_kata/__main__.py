"""Command line entry point. Run `uv run python -m w25_coding_kata --help`."""

import argparse
import sys
from pathlib import Path

from .runner import (
    PROBLEMS,
    SOLUTIONS,
    STARTER,
    WRONG,
    Outcome,
    Problem,
    as_json,
    judge,
    judge_safely,
    minutes_used,
    start,
)

PRACTICE = Path(".runs/practice")


def short(text: str, limit: int = 88) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def show_failure(outcome: Outcome) -> None:
    if outcome.given:
        print(f"      input   {short(outcome.given)}")
    if outcome.detail:
        print(f"      result  {short(outcome.detail)}")


def demo() -> None:
    print("Nine problems, one check each, three kinds of answer\n")
    print(f"{'problem':16}{'topic':8}{'minutes':>7}   {'starter':13}{'reference'}")
    for problem in PROBLEMS.values():
        starter = judge(problem, STARTER / f"{problem.name}.py")
        reference = judge(problem, SOLUTIONS / f"{problem.name}.py")
        done = f"{reference.status} {reference.cases} inputs"
        print(f"{problem.name:16}{problem.topic:8}{problem.minutes:7}   {starter.status:13}{done}")
    print("\nWrong answers, each a mistake people really make")
    for path in sorted(WRONG.glob("*.py")):
        name, _, mistake = path.stem.partition("__")
        outcome = judge(PROBLEMS[name], path)
        label = f"{name}, {mistake.replace('_', ' ')}"
        print(f"  {label:36}{outcome.status} on input {outcome.cases}")
        show_failure(outcome)


def check_folder(problems: list[Problem], folder: Path, seconds: float) -> bool:
    passed = 0
    for problem in problems:
        outcome = judge_safely(problem, folder / f"{problem.name}.py", seconds)
        used = minutes_used(problem, folder)
        spent = "" if used is None else f"  {used:.0f} of {problem.minutes} minutes"
        print(f"{problem.name:16}{outcome.status}{spent}")
        if outcome.status not in ("passed", "not started"):
            show_failure(outcome)
        passed += outcome.status == "passed"
    print(f"{passed} of {len(problems)} passed")
    return passed == len(problems)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w25_coding_kata", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run every starter, reference and wrong answer")
    begin = commands.add_parser("start", help="copy a starter and start the clock")
    begin.add_argument("problem", choices=PROBLEMS)
    begin.add_argument("--folder", type=Path, default=PRACTICE)
    check = commands.add_parser("check", help="check answers in a folder")
    check.add_argument("--folder", type=Path, default=PRACTICE)
    check.add_argument("--problem", choices=PROBLEMS)
    check.add_argument("--seconds", type=float, default=20, help="stop an answer after this long")
    inner = commands.add_parser("judge", help="check one file and print JSON (used by check)")
    inner.add_argument("problem", choices=PROBLEMS)
    inner.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    if args.command == "demo":
        demo()
        return 0
    if args.command == "judge":
        print(as_json(judge(PROBLEMS[args.problem], args.path)))
        return 0
    if args.command == "start":
        problem = PROBLEMS[args.problem]
        path, new = start(problem, args.folder)
        print(f"{problem.story}. Target: {problem.minutes} minutes.")
        print(f"{'Started. Edit' if new else 'Already started, nothing changed. Edit'} {path}")
        return 0
    problems = [PROBLEMS[args.problem]] if args.problem else list(PROBLEMS.values())
    return 0 if check_folder(problems, args.folder, args.seconds) else 1


if __name__ == "__main__":
    sys.exit(main())
