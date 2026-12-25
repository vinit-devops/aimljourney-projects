"""Attack the log, lose answers and stop the program at bad moments."""

import json
import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .audit import START, Checkpoint, checkpoint, digest, rows, verify
from .bank import Bank, BankTimeout, Fault
from .db import connect, set_up
from .ledger import balance, total
from .payments import Payments

COMPANY = Path(__file__).parent.parent / "fixtures/company.json"


def new_company(path: Path | str = ":memory:") -> sqlite3.Connection:
    db = connect(path)
    set_up(db, COMPANY)
    return db


def _unlock(db: sqlite3.Connection) -> None:
    """An administrator can simply drop the triggers. That's why triggers aren't enough."""
    db.execute("DROP TRIGGER audit_no_UPDATE")
    db.execute("DROP TRIGGER audit_no_DELETE")


def _rebuild(db: sqlite3.Connection) -> None:
    previous = START
    for row in rows(db):
        content = (*row[:6], previous)
        previous = digest(content)
        db.execute(
            "UPDATE audit SET previous = ?, hash = ? WHERE seq = ?", (content[6], previous, row[0])
        )


def _edit(db: sqlite3.Connection) -> None:
    for seq, detail in db.execute("SELECT seq, detail FROM audit").fetchall():
        values = json.loads(detail)
        if "cents" in values:
            values["cents"] = 1
            text = json.dumps(values, sort_keys=True)
            db.execute("UPDATE audit SET detail = ? WHERE seq = ?", (text, seq))
            return


def _edit_and_rebuild(db: sqlite3.Connection) -> None:
    _edit(db)
    _rebuild(db)


def _delete_and_renumber(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM audit WHERE seq = 2")
    db.execute("UPDATE audit SET seq = seq - 1 WHERE seq > 2")


ATTACKS: dict[str, Callable[[sqlite3.Connection], object]] = {
    "nothing": lambda db: None,
    "change an amount": _edit,
    "delete entry 2": lambda db: db.execute("DELETE FROM audit WHERE seq = 2"),
    "delete entry 2, renumber the rest": _delete_and_renumber,
    "cut off the last two entries": lambda db: db.execute(
        "DELETE FROM audit WHERE seq > (SELECT MAX(seq) FROM audit) - 2"
    ),
    "change an amount, recompute all": _edit_and_rebuild,
}


@dataclass(frozen=True)
class Attack:
    name: str
    alone: str | None
    with_checkpoint: str | None


def attack_log(source: sqlite3.Connection) -> list[Attack]:
    """Run each attack on a fresh copy, then verify with and without the outside checkpoint."""
    trusted: Checkpoint = checkpoint(source)
    results = []
    for name, attack in ATTACKS.items():
        copy = sqlite3.connect(":memory:", isolation_level=None)
        source.backup(copy)
        _unlock(copy)
        attack(copy)
        results.append(Attack(name, verify(copy), verify(copy, trusted)))
        copy.close()
    return results


@dataclass(frozen=True)
class Storm:
    name: str
    wanted: int
    transfers: int
    overpaid_cents: int


def storm(count: int, trouble: float, seed: int) -> list[Storm]:
    """Send payouts through a bad connection, with clients that retry when no answer comes."""

    def flaky(rng: random.Random) -> Callable[[], Fault]:
        def fault() -> Fault:
            return rng.choice(("lost request", "lost answer")) if rng.random() < trouble else "none"

        return fault

    amounts = [random.Random(seed + n).randint(1_000, 9_000) for n in range(count)]
    naive = Bank(":memory:", flaky(random.Random(seed)))
    for number, cents in enumerate(amounts):
        for _ in range(20):
            try:
                naive.pay(None, f"courier-{number}", cents)
                break
            except BankTimeout:
                continue
    db, bank = new_company(), Bank(":memory:", flaky(random.Random(seed)))
    payments = Payments(db, bank)
    for number, cents in enumerate(amounts):
        for _ in range(3):  # An impatient client repeats itself whatever we answer.
            payments.pay(f"payout-{number}", f"courier-{number}", cents, "omar")
    for _ in range(200):
        if not payments.reconcile()["still unknown"]:
            break
    if total(db) or balance(db, "in transit"):
        raise RuntimeError("the ledger doesn't balance")
    results = []
    for name, used in (("retry without a reference", naive), ("one key per payout", bank)):
        transfers, cents = used.paid()
        results.append(Storm(name, count, transfers, cents - sum(amounts)))
    return results


class Crash(BaseException):
    """Not an Exception, so no handler in the payment code can swallow it."""


@dataclass(frozen=True)
class Recovery:
    point: str
    before: str
    after: str
    transfers: int


def crash_at(point: str, folder: Path) -> Recovery:
    """Stop at `point`, open both databases again and let the reconciler finish the job."""

    def reached(here: str) -> None:
        if here == point:
            raise Crash

    ours, theirs = folder / f"{point}.db", folder / f"{point}-bank.db"
    db, bank = new_company(ours), Bank(theirs)
    try:
        Payments(db, bank, reached).pay("payout-1", "courier-7", 4_200, "omar")
    except Crash:
        pass
    db.close()
    bank.db.close()

    db, bank = connect(ours), Bank(theirs)
    payments = Payments(db, bank)
    before = payments.get("payout-1")
    payments.reconcile()
    payments.pay("payout-1", "courier-7", 4_200, "omar")  # The client asks again as well.
    after = payments.get("payout-1")
    result = Recovery(
        point, before.state if before else "none", after.state if after else "none", bank.paid()[0]
    )
    db.close()
    bank.db.close()
    return result
