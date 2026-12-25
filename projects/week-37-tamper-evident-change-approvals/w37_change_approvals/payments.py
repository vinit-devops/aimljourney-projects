"""Pay once. We record the intent, ask the bank, then record the result."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from .audit import digest, record
from .bank import Bank, BankTimeout
from .db import transaction
from .ledger import balance, post

# "sending" covers everything we can't be sure of: still on its way, timed out or crashed.
MOVES = {"sending": {"paid", "declined"}, "paid": set[str](), "declined": set[str]()}
POINTS = ("intent saved", "bank answered", "result saved")


class Refused(Exception):
    """The request breaks a rule. Nothing was sent."""


@dataclass(frozen=True)
class Payment:
    key: str
    payee: str
    cents: int
    state: str


def _no_crash(point: str) -> None:
    """Tests replace this to stop the program at a chosen point."""


class Payments:
    def __init__(
        self, db: sqlite3.Connection, bank: Bank, reached: Callable[[str], None] = _no_crash
    ) -> None:
        self.db, self.bank, self.reached = db, bank, reached

    def get(self, key: str) -> Payment | None:
        row = self.db.execute(
            "SELECT key, payee, cents, state FROM payments WHERE key = ?", (key,)
        ).fetchone()
        return Payment(*row) if row else None

    def pay(self, key: str, payee: str, cents: int, actor: str) -> Payment:
        """Start a payout, or report on the one that already has this key."""
        fingerprint = digest({"payee": payee, "cents": cents})
        problem = None
        with transaction(self.db):
            row = self.db.execute(
                "SELECT fingerprint FROM payments WHERE key = ?", (key,)
            ).fetchone()
            if row is not None:
                known = self.get(key)
                if row[0] == fingerprint and known is not None:
                    return known  # A replay. It reports the state and sends nothing.
                problem = "key was used for a different payment"
            elif cents <= 0:
                problem = "amount must be positive"
            elif cents > (limit := self._limit()):
                problem = f"{cents} is over the limit of {limit}"
            elif cents > balance(self.db, "cash"):
                problem = "not enough cash"
            if problem:
                record(self.db, actor, "payment.refused", key, reason=problem)
            else:
                self.db.execute(
                    "INSERT INTO payments VALUES (?, ?, ?, ?, 'sending')",
                    (key, fingerprint, payee, cents),
                )
                # Set the money aside now, so two payouts can't spend the same cash.
                post(self.db, f"{key}:reserve", {"cash": -cents, "in transit": cents})
                record(self.db, actor, "payment.sending", key, payee=payee, cents=cents)
        if problem:
            raise Refused(problem)
        self.reached("intent saved")
        # No transaction is open here. A slow bank must not lock our database.
        try:
            outcome = self.bank.pay(key, payee, cents)
        except BankTimeout:
            return Payment(key, payee, cents, "sending")
        self.reached("bank answered")
        self._finish(key, outcome, actor)
        self.reached("result saved")
        return Payment(key, payee, cents, outcome)

    def _limit(self) -> int:
        return self.db.execute(
            "SELECT value FROM settings WHERE name = 'payout_limit_cents'"
        ).fetchone()[0]

    def _finish(self, key: str, outcome: str, actor: str) -> None:
        with transaction(self.db):
            payment = self.get(key)
            if payment is None or outcome not in MOVES[payment.state]:
                return  # Someone else finished it first.
            self.db.execute("UPDATE payments SET state = ? WHERE key = ?", (outcome, key))
            target = f"payee:{payment.payee}" if outcome == "paid" else "cash"
            lines = {"in transit": -payment.cents, target: payment.cents}
            post(self.db, f"{key}:{outcome}", lines)
            record(self.db, actor, f"payment.{outcome}", key, cents=payment.cents)

    def reconcile(self) -> dict[str, int]:
        """Settle every unknown outcome by asking the bank, never by guessing."""
        counts = {"paid": 0, "declined": 0, "still unknown": 0}
        rows = self.db.execute(
            "SELECT key, payee, cents, state FROM payments WHERE state = 'sending' ORDER BY key"
        ).fetchall()
        for payment in (Payment(*row) for row in rows):
            outcome = self.bank.lookup(payment.key)
            if outcome is None:
                # The bank never saw it. Sending again is safe because the reference is the same.
                try:
                    outcome = self.bank.pay(payment.key, payment.payee, payment.cents)
                except BankTimeout:
                    counts["still unknown"] += 1
                    continue
            self._finish(payment.key, outcome, "reconciler")
            counts[outcome] += 1
        return counts
