"""Command line entry point. Run `uv run python -m w37_change_approvals --help`."""

import argparse
import json
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from .audit import checkpoint, rows, verify
from .bank import Bank
from .changes import Blocked, Changes
from .experiments import attack_log, crash_at, new_company, storm
from .ledger import balance, total
from .payments import POINTS, Payments, Refused


def attempt(label: str, action: Callable[[], object]) -> None:
    try:
        action()
        print(f"  {label}: ok")
    except (Blocked, Refused) as exc:
        print(f"  {label}: blocked, {exc}")


def walk_through(db: sqlite3.Connection, value: int) -> None:
    """Take one limit change from proposal to effect, with everybody trying shortcuts."""
    changes = Changes(db)
    changes.propose("CR-1", "nadia", "payout_limit_cents", value - 1, "Bulk couriers in January")
    changes.submit("CR-1", "nadia")
    attempt("Nadia approves her own change", lambda: changes.approve("CR-1", "nadia"))
    attempt("the release bot approves", lambda: changes.approve("CR-1", "release-bot"))
    changes.run_check("CR-1")
    attempt("Omar approves", lambda: changes.approve("CR-1", "omar"))
    changes.edit("CR-1", "nadia", value)
    print(f"  Nadia then edits the value to {value}")
    attempt("the bot applies it", lambda: changes.apply("CR-1", "release-bot"))
    changes.run_check("CR-1")
    attempt("Omar approves again", lambda: changes.approve("CR-1", "omar"))
    attempt("the bot applies it", lambda: changes.apply("CR-1", "release-bot"))
    attempt("Lena from finance approves", lambda: changes.approve("CR-1", "lena"))
    attempt("the bot applies it", lambda: changes.apply("CR-1", "release-bot"))
    if changes.get("CR-1").state == "applied":
        print(f"  applying it again has an effect: {changes.apply('CR-1', 'release-bot')}")


def print_storm(count: int, trouble: float, seed: int) -> None:
    print(f"{count} payouts, {trouble:.0%} of bank calls lose the request or the answer")
    for row in storm(count, trouble, seed):
        print(f"  {row.name:26}{row.transfers:>4} transfers, ", end="")
        print(f"{row.transfers - row.wanted} too many, overpaid {row.overpaid_cents / 100:.2f}")


def print_crashes() -> None:
    print("Stop the program at three points, restart, reconcile, and let the client retry")
    with tempfile.TemporaryDirectory() as folder:
        for point in POINTS:
            row = crash_at(point, Path(folder))
            print(f"  after '{row.point}': {row.before} -> {row.after}, ", end="")
            print(f"bank transfers {row.transfers}")


def print_attacks(db: sqlite3.Connection) -> None:
    print("Someone with full database access edits a copy of the log")
    print(f"  {'attack':35}{'chain alone':38}with outside checkpoint")
    for row in attack_log(db):
        print(f"  {row.name:35}{row.alone or 'looks fine':38}{row.with_checkpoint or 'looks fine'}")


def demo() -> None:
    print("The bank is a stand-in with its own database. No money moves.\n")
    db, bank = new_company(), Bank(":memory:")
    payments = Payments(db, bank)
    print("1. Raise the payout limit")
    attempt("pay 2800.00", lambda: payments.pay("p-1", "courier-7", 280_000, "omar"))
    walk_through(db, 300_000)

    print("\n2. Pay, and ask again")
    states = {payments.pay("p-1", "courier-7", 280_000, "omar").state for _ in range(3)}
    print(f"  three identical requests: {', '.join(states)}, bank transfers {bank.paid()[0]}")
    attempt("same key, other amount", lambda: payments.pay("p-1", "courier-7", 1, "omar"))
    print(f"  cash {balance(db, 'cash') / 100:.2f}, ", end="")
    print(f"courier {balance(db, 'payee:courier-7') / 100:.2f}, sum of all entries {total(db)}")

    print("\n3. ", end="")
    print_storm(200, 0.3, 1)
    print("\n4. ", end="")
    print_crashes()
    print("\n5. ", end="")
    print_attacks(db)
    print(f"\nThe untouched log has {checkpoint(db).count} entries, problems: {verify(db)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w37_change_approvals", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="approve a change, pay, crash and attack the log")
    change = commands.add_parser("change", help="take a new limit through the approval rules")
    change.add_argument("--value", type=int, default=300_000)
    change.add_argument("--log", action="store_true", help="print the audit log as well")
    bad = commands.add_parser("storm", help="pay over a bad connection")
    bad.add_argument("--payouts", type=int, default=200)
    bad.add_argument("--trouble", type=float, default=0.3)
    bad.add_argument("--seed", type=int, default=1)
    commands.add_parser("crash", help="stop at three points and recover")
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
    elif args.command == "change":
        db = new_company()
        print(f"New limit: {args.value} cents")
        walk_through(db, args.value)
        for row in rows(db) if args.log else []:
            detail = json.loads(row[5])
            print(f"  {row[0]:>2} {row[7][:8]} {row[2]:12} {row[3]:24} {detail}")
    elif args.command == "storm":
        if not 1 <= args.payouts <= 500 or not 0 <= args.trouble <= 0.9:
            print("need 1 to 500 payouts and trouble between 0 and 0.9", file=sys.stderr)
            return 2
        print_storm(args.payouts, args.trouble, args.seed)
    else:
        print_crashes()
    return 0


if __name__ == "__main__":
    sys.exit(main())
