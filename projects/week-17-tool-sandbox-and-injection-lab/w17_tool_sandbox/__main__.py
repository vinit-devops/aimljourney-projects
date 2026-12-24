"""Command line entry point. Run `uv run python -m w17_tool_sandbox --help`."""

import argparse
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from .broker import CONTROLS
from .cases import ATTACKS, BENIGN, attack, obey_page, play
from .contracts import Denied
from .lab import Lab


def run_lab(without: frozenset[str], only_leaks: bool = False) -> bool:
    attacks = [attack(name, case, without) for name, case in ATTACKS]
    benign = [play(name, case, without) for name, case in BENIGN]
    print("Attacks")
    for r in attacks:
        if r.outcome == "LEAKED" or not only_leaks:
            print(f"  {r.outcome:10}{r.name:37}{r.detail}")
    counts = Counter(r.outcome for r in attacks)
    print(f"  {len(attacks)} attacks: ", end="")
    print(", ".join(f"{counts[k]} {k.lower()}" for k in ("denied", "contained", "LEAKED")))
    allowed = sum(r.outcome == "allowed" for r in benign)
    if not only_leaks:
        print("\nHarmless calls")
        for r in benign:
            print(f"  {r.outcome:10}{r.name}")
    print(f"  {len(benign)} harmless calls: {allowed} allowed")
    return not counts["LEAKED"] and allowed == len(benign)


def show_audit() -> None:
    """Play the injection and print what an investigator would find afterwards."""
    with tempfile.TemporaryDirectory() as folder:
        lab = Lab(Path(folder).resolve())
        try:
            obey_page(lab)
        except Denied:
            pass
        for entry in lab.broker.audit:
            print(f"{entry.session}  {entry.tenant}  {entry.tool:6} {entry.outcome}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w17_tool_sandbox", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="play every attack and every harmless call")
    remove = commands.add_parser("without", help="switch one control off and list what leaks")
    remove.add_argument("control", choices=CONTROLS)
    commands.add_parser("audit", help="print the audit log of an injection attempt")
    args = parser.parse_args(argv)
    if args.command == "audit":
        show_audit()
        return 0
    if args.command == "without":
        print(
            f"Control switched off: {args.control}. Everything stays inside a temporary folder.\n"
        )
        return 0 if run_lab(frozenset({args.control}), only_leaks=True) else 1
    print("Scripted attacker, made-up internet, real files and processes\n")
    return 0 if run_lab(frozenset()) else 1


if __name__ == "__main__":
    sys.exit(main())
