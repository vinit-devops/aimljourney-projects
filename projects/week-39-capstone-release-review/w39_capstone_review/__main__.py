"""Command line: `uv run python -m w39_capstone_review demo`."""

import argparse
import os
import sys
from pathlib import Path

from .evidence import check_bundle, write_bundle
from .practice import (
    Rehearsal,
    answer_key,
    design_cases,
    load_findings,
    numbered_patch,
    score_rehearsal,
    score_review,
)
from .sabotage import BUILDS
from .verifier import FIXTURES, Report, read_json, verify, wilson


def show(report: Report, failures: int) -> None:
    print(f"Build {report.build}: {report.cases} evaluation cases")
    for gate in report.gates:
        print(f"  {gate.name:<9} {gate.verdict:<10} {gate.detail}")
        shown = gate.failures if gate.name not in ("answers", "actions") else []
        for failure in shown[:failures]:
            print(f"{'':12}- {failure}")
        if len(shown) > failures:
            print(f"{'':12}- and {len(shown) - failures} more")
    print(f"  Decision: {'SHIP' if report.ship else 'DO NOT SHIP'}")


def demo() -> int:
    print("The model is a rule-based stand-in. Databases, crashes and deletions are real.\n")
    release = verify()
    show(release, 3)
    print("\nWhat it got wrong (each is a known weakness, not a surprise):")
    for name in ("answers", "actions"):
        failures = release.gate(name).failures
        for failure in failures[:3]:
            print(f"  {name}: {failure}")
        if len(failures) > 3:
            print(f"  {name}: and {len(failures) - 3} more")
    print("\nThe same verifier on other builds\n")
    for build in ("first-candidate", "new-key-each-try", "keeps-copies"):
        report = verify(build)
        bad = [g for g in report.gates if g.verdict != "pass"]
        print(f"Build {build}: {'SHIP' if report.ship else 'DO NOT SHIP'}")
        for gate in bad:
            reason = gate.detail if gate.verdict == "undecided" else gate.failures[0]
            print(f"  {gate.name} {gate.verdict}: {reason}")
    high = wilson(0, len(read_json("attacks.json")))[1]
    print(
        f"\nWhat no failed attack proves: with this few, up to {high:.0%} could still get through."
    )
    print("Open risks accepted by a named person:")
    for risk in read_json("risks.json"):
        if risk["accepted_by"]:
            print(f"  {risk['id']} {risk['risk']} ({risk['accepted_by']}, until {risk['until']})")
    return 0


def matrix() -> int:
    """Every sabotaged build must be stopped, or the verifier has a blind spot."""
    missed = 0
    for build, kind in BUILDS.items():
        report = verify(build)
        stopped = [g.name for g in report.gates if g.verdict != "pass"]
        expected = build == "release"
        missed += report.ship != expected
        doc = (kind.__doc__ or "").strip().splitlines()[0] if not expected else "The real build."
        print(f"{build:<17} {'ship' if report.ship else 'stop: ' + ', '.join(stopped)}")
        print(f"{'':17} {doc}")
    print(f"\n{missed} builds judged wrongly")
    return 1 if missed else 0


def die(point: str, wanted: str) -> None:
    if point == wanted:
        os._exit(9)  # No cleanup, no exception handlers: as close to a power cut as we can get.


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w39_capstone_review", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo")
    commands.add_parser("sabotage")
    one = commands.add_parser("verify")
    one.add_argument("--build", choices=BUILDS, default="release")
    one.add_argument("--answers", type=float, help="target rate for answers, 0 to 1")
    one.add_argument("--actions", type=float, help="target rate for actions, 0 to 1")
    one.add_argument("--out", type=Path, help="write an evidence bundle here")
    check = commands.add_parser("check-evidence")
    check.add_argument("folder", type=Path)
    check.add_argument("--manifest", help="hash recorded at sign-off")
    commands.add_parser("review")
    score = commands.add_parser("score-review")
    score.add_argument("--findings", type=Path, default=FIXTURES / "review/sample_findings.json")
    case = commands.add_parser("design-case")
    case.add_argument("--id", choices=design_cases(), default="support")
    rehearse = commands.add_parser("score-case")
    rehearse.add_argument("--rehearsal", type=Path, default=FIXTURES / "sample_rehearsal.json")
    work = commands.add_parser("worker")
    work.add_argument("--folder", type=Path, required=True)
    work.add_argument("--build", choices=BUILDS, default="release")
    work.add_argument("--crash", default="none")
    args = parser.parse_args(argv)

    if args.command == "demo":
        return demo()
    if args.command == "sabotage":
        return matrix()
    if args.command == "verify":
        targets = read_json("targets.json")
        targets |= {k: getattr(args, k) for k in targets if getattr(args, k) is not None}
        report = verify(args.build, targets)
        show(report, 5)
        if args.out:
            print(f"  Evidence in {args.out}. Keep this hash elsewhere:")
            print(f"  {write_bundle(report, args.out)}")
        return 0 if report.ship else 1
    if args.command == "check-evidence":
        problems = check_bundle(args.folder, args.manifest)
        print("\n".join(problems) or "Evidence is complete and matches the current code.")
        return 1 if problems else 0
    if args.command == "review":
        print(numbered_patch())
        print("\nKinds: " + ", ".join(sorted({d.kind for d in answer_key()} | {"style", "naming"})))
    if args.command == "score-review":
        result = score_review(load_findings(args.findings), answer_key())
        print(f"{result.points} of {result.possible} points, precision {result.precision:.0%}")
        print(f"Found: {', '.join(d.kind for d in result.found) or 'nothing'}")
        for alarm in result.false_alarms:
            print(f"Not a defect in the key: line {alarm.line}, {alarm.kind}")
        for defect in result.missed:
            print(f"Missed ({defect.severity}), near line {defect.line}. Ask: {defect.ask}")
    if args.command == "design-case":
        chosen = design_cases()[args.id]
        print(f"{chosen.prompt}\n\nPlan ({sum(s.minutes for s in chosen.stages)} minutes)")
        clock = 0
        for stage in chosen.stages:
            print(f"  {clock:02d} to {clock + stage.minutes:02d}  {stage.name}")
            clock += stage.minutes
        print(f"\nHalfway through, read this: {chosen.twist}\n\nRubric, 0 to 4 each")
        for item in chosen.rubric:
            print(f"  {item.name}\n    1: {item.weak}\n    4: {item.strong}")
    if args.command == "score-case":
        rehearsal = Rehearsal.model_validate_json(args.rehearsal.read_text())
        chosen = design_cases()[rehearsal.case]
        total, notes = score_rehearsal(rehearsal, chosen)
        print(f"{chosen.id}: {total} of {4 * len(chosen.rubric)} points")
        print("\n".join(f"  {note}" for note in notes))
    if args.command == "worker":
        platform = BUILDS[args.build](args.folder, crash=lambda point: die(point, args.crash))
        print("\n".join(platform.resume()) or "nothing to resume")
        platform.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
