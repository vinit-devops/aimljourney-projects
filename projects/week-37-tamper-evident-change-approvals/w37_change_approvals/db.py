"""One SQLite file and one rule: whoever opens the transaction is the one who ends it."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

TABLES = """
CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY, posting TEXT NOT NULL, account TEXT NOT NULL,
  cents INTEGER NOT NULL CHECK(cents <> 0), UNIQUE(posting, account));
CREATE TABLE IF NOT EXISTS payments(
  key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payee TEXT NOT NULL,
  cents INTEGER NOT NULL CHECK(cents > 0), state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(
  name TEXT PRIMARY KEY, value INTEGER NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS people(name TEXT PRIMARY KEY, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes(
  id TEXT PRIMARY KEY, author TEXT NOT NULL, setting TEXT NOT NULL, value INTEGER NOT NULL,
  reason TEXT NOT NULL, base_version INTEGER NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals(
  change TEXT NOT NULL REFERENCES changes(id), person TEXT NOT NULL, digest TEXT NOT NULL,
  PRIMARY KEY(change, person));
CREATE TABLE IF NOT EXISTS checks(
  change TEXT NOT NULL REFERENCES changes(id), digest TEXT NOT NULL, passed INTEGER NOT NULL,
  PRIMARY KEY(change, digest));
CREATE TABLE IF NOT EXISTS audit(
  seq INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  subject TEXT NOT NULL, detail TEXT NOT NULL, previous TEXT NOT NULL, hash TEXT NOT NULL);
"""
for _table in ("entries", "audit"):
    for _verb in ("UPDATE", "DELETE"):
        TABLES += (
            f"CREATE TRIGGER IF NOT EXISTS {_table}_no_{_verb} BEFORE {_verb} ON {_table}"
            f" BEGIN SELECT RAISE(ABORT, '{_table} is append-only'); END;\n"
        )


def connect(path: Path | str) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(TABLES)
    return db


@contextmanager
def transaction(db: sqlite3.Connection) -> Iterator[None]:
    """Only the outermost caller uses this. Helpers write to `db` and never commit."""
    if db.in_transaction:
        raise RuntimeError("a transaction is already open, and it has another owner")
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def set_up(db: sqlite3.Connection, fixture: Path) -> None:
    from .ledger import post

    company = json.loads(fixture.read_text())
    with transaction(db):
        db.executemany("INSERT INTO people VALUES (?, ?)", company["people"].items())
        db.execute(
            "INSERT INTO settings VALUES ('payout_limit_cents', ?, 1)",
            (company["payout_limit_cents"],),
        )
        cash = company["cash_cents"]
        post(db, "opening", {"cash": cash, "owner": -cash})
