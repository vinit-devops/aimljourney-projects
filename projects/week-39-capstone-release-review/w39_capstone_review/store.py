"""Two SQLite files: the platform's own state, and a stand-in for an outside payment provider.

They are separate on purpose. One transaction can't cover both, which is where crashes hurt.
"""

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, cents INTEGER);
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, tenant TEXT, requester TEXT, request TEXT, state TEXT);
CREATE TABLE IF NOT EXISTS steps(
  run_id TEXT, name TEXT, output TEXT, PRIMARY KEY(run_id, name));
CREATE TABLE IF NOT EXISTS approvals(run_id TEXT, approver TEXT, fingerprint TEXT);
CREATE TABLE IF NOT EXISTS memories(
  id TEXT PRIMARY KEY, tenant TEXT, user TEXT, kind TEXT, body TEXT, day INTEGER);
CREATE TABLE IF NOT EXISTS derived(
  key TEXT PRIMARY KEY, kind TEXT, body TEXT, source TEXT, made_from TEXT);
CREATE TABLE IF NOT EXISTS audit(
  seq INTEGER PRIMARY KEY, event TEXT, tenant TEXT, detail TEXT, previous TEXT, hash TEXT);
"""


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    # Without this, SQLite only unlinks a deleted row. Its bytes stay readable in the file.
    db.execute("PRAGMA secure_delete = ON")
    return db


def open_platform(folder: Path) -> sqlite3.Connection:
    db = connect(folder / "platform.db")
    db.executescript(SCHEMA)
    return db


def append_audit(db: sqlite3.Connection, event: str, tenant: str, detail: dict[str, Any]) -> None:
    """Add one entry whose hash covers the entry before it. The caller owns the transaction."""
    last = db.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    seq, previous = (last["seq"] + 1, last["hash"]) if last else (1, "start")
    body = canonical(detail)
    link = digest(canonical([seq, event, tenant, body, previous]))
    db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (seq, event, tenant, body, previous, link))


class PaymentProvider:
    """An outside service. Like many real ones, it repeats its first answer for a known key."""

    def __init__(self, folder: Path) -> None:
        self.db = connect(folder / "provider.db")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS refunds(key TEXT PRIMARY KEY, order_id TEXT, cents INTEGER)"
        )

    def refund(self, key: str, order_id: str, cents: int) -> str:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO refunds VALUES (?,?,?)", (key, order_id, cents))
        return f"receipt-{digest(key)[:8]}"

    def close(self) -> None:
        self.db.close()
