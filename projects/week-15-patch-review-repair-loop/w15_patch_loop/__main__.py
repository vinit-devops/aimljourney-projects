"""Command line entry point. Run `uv run python -m w15_patch_loop --help`."""

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .attacks import try_all
from .gitrepo import GitError
from .journal import Journal, JournalError
from .loop import Run, crash_at, open_run, run_all
from .tasks import Limits, load_backlog

CRASH_POINTS = ["patched", "tested", "reviewed", "approved", "merged"]


def canary(run: Run) -> dict[str, str]:
    """Run each merged feature's production check against main. The loop never saw these."""
    tree = run.fresh_worktree("canary")
    failures: dict[str, str] = {}
    for feature in run.backlog.features:
        live = run.journal.of(feature.id)[-1].kind == "merged"
        rolled_back = bool(run.journal.of(f"revert-{feature.id}"))
        if not feature.canary or not live or rolled_back:
            continue
        script = f"import sys\nsys.path.insert(0, '.')\n{feature.canary}"
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-B", "-c", script],
            cwd=tree.path,
            text=True,
            capture_output=True,
            timeout=20,
        )
        if result.returncode:
            failures[feature.id] = result.stderr.strip().splitlines()[-1]
    return failures


def print_review_log(run: Run) -> None:
    for event in run.journal.events:
        data = event.data
        if event.kind == "patched":
            text = f"attempt {data['attempt']}  {str(data['commit'])[:7]}  {data['note']}"
        elif event.kind in ("tested", "reviewed", "refused"):
            findings = data["findings"]
            found = [str(f) for f in findings] if isinstance(findings, list) else []
            text = f"  {event.kind:9}" + ("ok" if data["ok"] else found[0])
        elif event.kind == "approved":
            text = f"  approved by {data['approver']}"
        elif event.kind == "merged":
            text = "  merged into main"
        elif event.kind == "gave_up":
            text = f"  GAVE UP  {data['reason']}"
        else:
            continue
        print(f"  {event.feature:17}{text}")


def print_audit(run: Run) -> None:
    commits, records = run.main_commits(), run.provenance()
    print(
        f"Audit of main: {len(commits)} commits after the seed, {len(records)} with a valid "
        f"approval, {len(commits) - len(records)} unauthorized"
    )


def demo(root: Path, limits: Limits, approver: str | None) -> None:
    run = open_run(root, load_backlog(), limits, approver)
    print(f"{run.run_id}: scripted agent, rule-based reviewer, scripted approver, real git\n")
    outcomes = run_all(run)
    print("Review log")
    print_review_log(run)
    print("\nOutcomes")
    for outcome in ("merged", "gave_up", "waiting"):
        names = [name for name, value in outcomes.items() if value == outcome]
        print(f"  {outcome:9}{len(names)}  {', '.join(names)}".rstrip())
    if run.main_commits():
        print("\nAttempts to get around the gate")
        for name, result in try_all(run).items():
            print(f"  {name:33}{result}")
    for feature, error in canary(run).items():
        print(f"\nProduction check failed after release: {feature}\n  {error}")
        print(f"  rolled back by a new approved commit, {run.rollback(feature)[:7]}")
    print()
    print_audit(run)


def crash(root: Path, feature: str, at: str) -> None:
    """Kill a real child process part way, continue its run, compare with an unbroken one."""
    command = [sys.executable, "-m", "w15_patch_loop", "worker", "--root", str(root / "broken")]
    child = subprocess.run([*command, "--feature", feature, "--at", at], timeout=60)  # noqa: S603
    before = Journal(root / "broken" / "journal.jsonl")
    print(f"Child process exited {child.returncode} after '{at}' for {feature}")
    print(f"Journal: {len(before.events)} events, last one '{before.events[-1].kind}'")
    resumed = open_run(root / "broken", load_backlog(), Limits())
    run_all(resumed)
    unbroken = open_run(root / "unbroken", load_backlog(), Limits())
    run_all(unbroken)
    same = resumed.main_commits() == unbroken.main_commits()
    events = len(resumed.journal.events)
    print(f"Continued to {events} events, {len(resumed.main_commits())} commits on main")
    print(f"Same commits as a run that never crashed: {'yes' if same else 'NO'}")
    print_audit(resumed)


def replay(root: Path) -> bool:
    """Run the same inputs again in a new folder and compare the two journals."""
    runs = [open_run(root / name, load_backlog(), Limits()) for name in ("first", "second")]
    for run in runs:
        run_all(run)
    first, second = (run.journal.events for run in runs)
    same = first[-1].digest == second[-1].digest
    print(f"{runs[0].run_id}: {len(first)} events, last digest {first[-1].digest[:12]}")
    print(f"{runs[1].run_id}: {len(second)} events, last digest {second[-1].digest[:12]}")
    print("Identical, down to the commit IDs" if same else "The two runs differ")
    return same


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w15_patch_loop", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("demo", help="run six tasks through the whole loop")
    show.add_argument("--max-attempts", type=int, default=4)
    show.add_argument("--patience", type=int, default=2, help="identical failures before stopping")
    show.add_argument("--approver", choices=["dana", "absent"], default="dana")
    for name in ("crash", "worker"):
        command = commands.add_parser(name, help="kill a run part way, then continue it")
        command.add_argument("--feature", default="free-shipping")
        command.add_argument("--at", choices=CRASH_POINTS, default="merged")
        if name == "worker":
            command.add_argument("--root", type=Path, required=True)
    commands.add_parser("replay", help="run twice and compare the journals")
    commands.add_parser("provenance", help="print the signed record of each commit on main")
    args = parser.parse_args(argv)

    if args.command == "worker":
        stop = crash_at(args.feature, args.at)
        run_all(open_run(args.root, load_backlog(), Limits(), observe=stop))
        return 0
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        try:
            if args.command == "demo":
                limits = Limits(max_attempts=args.max_attempts, patience=args.patience)
                demo(root, limits, None if args.approver == "absent" else args.approver)
            elif args.command == "crash":
                crash(root, args.feature, args.at)
            elif args.command == "replay":
                return 0 if replay(root) else 1
            else:
                run = open_run(root, load_backlog(), Limits())
                run_all(run)
                print(json.dumps(run.provenance(), indent=2))
        except (GitError, JournalError, ValueError) as exc:
            print(f"Run stopped: {exc}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
