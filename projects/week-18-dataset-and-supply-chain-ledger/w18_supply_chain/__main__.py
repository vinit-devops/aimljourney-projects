"""Command line entry point. Run `uv run python -m w18_supply_chain --help`."""

import argparse
import datetime as dt
import json
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from .attest import (
    NotTrusted,
    build_archive,
    explain_difference,
    make_statement,
    naive_archive,
    sign,
    verify,
)
from .bom import to_cyclonedx
from .data import load_rows, parse, predict, synthetic_policy
from .ledger import Ledger, LedgerError, digest
from .release import (
    DATASET,
    FIXTURES,
    Release,
    build_release,
    fill_ledger,
    load_threats,
    rebuild,
    run_checks,
    threat_status,
)

TODAY = dt.date(2026, 3, 2)


def print_datasets(ledger: Ledger) -> None:
    print("Datasets and models")
    for record in ledger.all():
        if record.step == "import":
            continue
        data = ledger.read(record.output)
        note = f"{len(data.splitlines())} rows" if record.name == "tickets" else ""
        if record.name == "router-model":
            test = [
                r for r in load_rows(ledger.read(ledger.get(DATASET).output)) if r.split == "test"
            ]
            right = sum(predict(data, r.text) == r.label for r in test)
            note = f"{right} of {len(test)} test rows right"
        print(f"  {record.ref:16}{record.output[:12]}  {note:26}from {', '.join(record.inputs)}")


def print_checks(ledger: Ledger, release: Release, today: dt.date) -> bool:
    checks = run_checks(ledger, release, today)
    for check in checks:
        print(f"  {'ok ' if not check.problems else 'NO '} {check.name}")
        for line in [*check.problems, *([check.note] if check.note else [])]:
            print(f"        {line}")
    return not any(c.problems for c in checks)


def forgeries(ledger: Ledger, release: Release) -> dict[str, Callable[[], None]]:
    """Ways to pass off something else as this release. Each one calls the real verifier."""
    r = release
    edited = json.loads(json.dumps(r.envelope).replace(str(r.envelope["payload"])[:8], "AAAAAAAA"))
    older = {**r.materials, DATASET: ledger.get("tickets@1").output}
    other_data = sign(make_statement("ticket-router.tar", digest(r.archive), older), r.key)
    foreign = make_statement("ticket-router.tar", digest(r.archive), r.materials)
    text = json.dumps(foreign).replace("ci.example.com", "laptop.example.net")
    return {
        "archive with one byte changed": lambda: verify(
            r.envelope, r.key, r.archive[:-1] + b"!", r.materials
        ),
        "statement edited after signing": lambda: verify(edited, r.key, r.archive, r.materials),
        "signed with another key": lambda: verify(
            sign(foreign, b"another key"), r.key, r.archive, r.materials
        ),
        "built on somebody's laptop": lambda: verify(
            sign(json.loads(text), r.key), r.key, r.archive, r.materials
        ),
        "trained on the old dataset": lambda: verify(other_data, r.key, r.archive, r.materials),
    }


def demo(ledger: Ledger) -> None:
    print("Invented tickets, libraries and advisories. Data digests and builds are real.\n")
    print_datasets(ledger)
    print("\nA fault is found in raw-february@1. What did it reach?")
    print(f"  {', '.join(ledger.descendants('raw-february@1'))}")

    print("\nSynthetic batch b, checked before it's allowed in")
    rows = load_rows(ledger.read(ledger.get(DATASET).output))
    batch = parse("synthetic-b", (FIXTURES / "synthetic/b.jsonl").read_bytes())
    for problem in synthetic_policy([*(r for r in rows if r.origin == "recorded"), *batch]):
        print(f"  refused: {problem}")

    releases = [build_release(ledger, name) for name in ("lock-1", "lock-2")]
    for release in releases:
        print(f"\nRelease check for {release.parts[0].ref}")
        good = print_checks(ledger, release, TODAY)
        print(f"  {'RELEASE' if good else 'BLOCKED'}")

    release = releases[-1]
    print("\nCan someone pass off another file as this release?")
    for name, attempt in forgeries(ledger, release).items():
        try:
            attempt()
            result = "ACCEPTED"
        except NotTrusted as exc:
            result = f"refused: {exc}"
        print(f"  {name:32}{result}")

    print("\nTwo builds of the same content")
    for label, pack in (("naive", naive_archive), ("reproducible", build_archive)):
        first, second = (
            rebuild(ledger, release, pack, when) for when in (1_600_000_000, 1_700_000_000)
        )
        same = "identical" if first == second else "differ in"
        print(f"  {label:14}{same} {', '.join(explain_difference(first, second))}".rstrip())

    print("\nThreat register")
    checks = run_checks(ledger, release, TODAY)
    for t in load_threats():
        print(f"  {t.id}  {threat_status(t, checks):11}{t.threat} ({t.govern})")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w18_supply_chain", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="build, check and attack two releases")
    check = commands.add_parser("release", help="run the release checks; exit 1 when blocked")
    check.add_argument("--lock", choices=["lock-1", "lock-2"], default="lock-2")
    check.add_argument("--today", type=dt.date.fromisoformat, default=TODAY)
    trace = commands.add_parser("trace", help="show what a file came from and what it reached")
    trace.add_argument("ref", help="for example tickets@2")
    commands.add_parser("bom", help="print the bill of materials as JSON")
    commands.add_parser("threats", help="print the threat register by NIST AI RMF function")
    args = parser.parse_args(argv)
    if args.command == "threats":
        for t in load_threats():
            print(f"{t.id} {t.threat}\n  Govern   {t.govern}\n  Map      {t.map}")
            print(f"  Measure  {t.measure or 'no automatic check'}\n  Manage   {t.manage}")
        return 0
    with tempfile.TemporaryDirectory() as folder:
        ledger = fill_ledger(Path(folder))
        if args.command == "demo":
            demo(ledger)
        elif args.command == "release":
            return 0 if print_checks(ledger, build_release(ledger, args.lock), args.today) else 1
        elif args.command == "bom":
            print(json.dumps(to_cyclonedx(build_release(ledger, "lock-2").parts), indent=2))
        else:
            try:
                print(f"made from: {', '.join(ledger.ancestors(args.ref)) or 'nothing recorded'}")
                print(f"reached:   {', '.join(ledger.descendants(args.ref)) or 'nothing'}")
            except LedgerError as exc:
                print(exc, file=sys.stderr)
                return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
