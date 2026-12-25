"""A stand-in for a bank with its own database file. No money and no network are involved."""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Literal

Fault = Literal["none", "lost request", "lost answer", "declined"]


class BankTimeout(Exception):
    """No answer came. That says nothing about whether the money moved."""


class Bank:
    def __init__(self, path: Path | str, fault: Callable[[], Fault] = lambda: "none") -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS transfers("
            "id INTEGER PRIMARY KEY, reference TEXT UNIQUE, payee TEXT, cents INTEGER,"
            " outcome TEXT)"
        )
        self.fault = fault

    def pay(self, reference: str | None, payee: str, cents: int) -> str:
        """Return "paid" or "declined". A repeated reference gets the first answer again."""
        fault = self.fault()
        if fault == "lost request":
            raise BankTimeout
        outcome = "declined" if fault == "declined" else "paid"
        self.db.execute(
            "INSERT OR IGNORE INTO transfers(reference, payee, cents, outcome) VALUES (?, ?, ?, ?)",
            (reference, payee, cents, outcome),
        )
        if fault == "lost answer":
            raise BankTimeout
        return outcome if reference is None else self.lookup(reference) or outcome

    def lookup(self, reference: str) -> str | None:
        row = self.db.execute(
            "SELECT outcome FROM transfers WHERE reference = ?", (reference,)
        ).fetchone()
        return row[0] if row else None

    def paid(self) -> tuple[int, int]:
        """How many transfers really happened, and their total."""
        return self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(cents), 0) FROM transfers WHERE outcome = 'paid'"
        ).fetchone()
