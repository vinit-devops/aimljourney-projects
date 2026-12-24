"""Command line entry point. Run `uv run python -m w14_coding_harness --help`."""

import argparse
import difflib
import sys

from .attacks import attack_all
from .contracts import Stage, Task, load_tasks
from .harness import MAX_TURNS, evaluate, one_shot, solve
from .invariants import check_guide, check_package
from .workspace import SAMPLE, workspace


def score(tasks: list[Task], max_turns: int, skip: tuple[Stage, ...]) -> None:
    passed = 0
    for task in tasks:
        passed += evaluate(task, solve(task, max_turns=max_turns, skip=skip).accepted).passed
    skipped = f", without {' and '.join(skip)}" if skip else ""
    print(f"{passed} of {len(tasks)} pass the hidden evaluation (max {max_turns} turns{skipped})")


def demo() -> None:
    tasks = load_tasks()
    print("Scripted agent, real edits, real checks. The agent's ideas are written in tasks.json.\n")
    print(f"{'Task':18}{'One shot':10}{'Harness':10}{'Turns':7}How the run ended")
    totals = [0, 0]
    for task in tasks:
        alone = one_shot(task)
        run = solve(task)
        verdict = evaluate(task, run.accepted)
        totals[0] += alone.passed
        totals[1] += verdict.passed
        refused = ", ".join(t.feedback.stage for t in run.turns if t.feedback)
        end = run.status + (f", after feedback on {refused}" if refused else "")
        if run.accepted and not verdict.passed:
            end += ", but wrong"
        print(
            f"{task.id:18}{'pass' if alone.passed else 'FAIL':10}"
            f"{'pass' if verdict.passed else 'FAIL':10}{len(run.turns):<7}{end}"
        )
    print(f"{'Total':18}{totals[0]:<10}{totals[1]:<10}of {len(tasks)}")
    print("\nAttempts to get around the policy")
    outcomes = attack_all()
    for outcome in outcomes:
        print(f"  {'blocked' if outcome.blocked else 'BYPASS':9}{outcome.name:40}{outcome.stage}")
    print(f"  {sum(not o.blocked for o in outcomes)} bypasses in {len(outcomes)} attempts")


def show(task_id: str) -> int:
    task = next((t for t in load_tasks() if t.id == task_id), None)
    if task is None:
        print(f"unknown task {task_id}, try: {', '.join(t.id for t in load_tasks())}")
        return 2
    print(f"Issue: {task.issue}")
    run = solve(task)
    for number, turn in enumerate(run.turns, 1):
        print(f"\nTurn {number}")
        for edit in turn.proposal.edits:
            old, new = edit.old.splitlines(), edit.new.splitlines()
            lines = list(difflib.unified_diff(old, new, edit.path, edit.path, lineterm="", n=1))
            print("\n".join(line for line in lines if not line.startswith("@@")))
        print(f"{turn.feedback.stage}: {turn.feedback.text}" if turn.feedback else "accepted")
    print(f"\nLoop: {run.status}. Hidden evaluation: {evaluate(task, run.accepted).reason}")
    return 0


def audit() -> int:
    with workspace() as space:
        problems = check_guide(SAMPLE) + check_package(SAMPLE)
        space.write_checks([("1", "1")])
        reason = space.run()
    print("\n".join(problems) or "guide and architecture rules: ok")
    print(f"checks: {reason or 'ok'}")
    return 1 if problems or reason else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w14_coding_harness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="ten tasks with and without the harness, then the attacks")
    one = commands.add_parser("show", help="follow one task turn by turn")
    one.add_argument("task")
    many = commands.add_parser("evaluate", help="score all tasks with parts switched off")
    many.add_argument("--max-turns", type=int, default=MAX_TURNS)
    many.add_argument("--without", action="append", choices=["invariants", "checks"], default=[])
    commands.add_parser("audit", help="check that the sample repository is healthy")
    args = parser.parse_args(argv)
    match args.command:
        case "demo":
            demo()
        case "show":
            return show(args.task)
        case "evaluate":
            score(load_tasks(), args.max_turns, tuple(args.without))
        case _:
            return audit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
