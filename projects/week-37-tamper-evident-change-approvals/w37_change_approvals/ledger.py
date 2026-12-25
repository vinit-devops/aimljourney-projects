"""Double-entry bookkeeping in whole cents. Money moves between accounts and never appears."""

import sqlite3


def post(db: sqlite3.Connection, posting: str, lines: dict[str, int]) -> None:
    """Write one balanced posting. The name is unique, so the same posting can't land twice."""
    if len(lines) < 2 or sum(lines.values()) != 0:
        raise ValueError(f"posting {posting} doesn't balance: {lines}")
    if not db.in_transaction:
        raise RuntimeError("a posting needs the caller's transaction")
    db.executemany(
        "INSERT INTO entries(posting, account, cents) VALUES (?, ?, ?)",
        [(posting, account, cents) for account, cents in lines.items()],
    )


def balance(db: sqlite3.Connection, account: str) -> int:
    """Add up the entries. There is no stored balance that could disagree with them."""
    return db.execute(
        "SELECT COALESCE(SUM(cents), 0) FROM entries WHERE account = ?", (account,)
    ).fetchone()[0]


def total(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COALESCE(SUM(cents), 0) FROM entries").fetchone()[0]
