"""A hash chain over the audit log, and a checkpoint that has to live somewhere else."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import Any

START = "0" * 64
AT = "2030-01-07T09:00:00Z"  # A fixed time keeps the lesson repeatable. Real logs use a clock.


@dataclass(frozen=True)
class Checkpoint:
    """The length and last hash at one moment. Worth nothing if it is stored next to the log."""

    count: int
    hash: str


def digest(value: object) -> str:
    """Hash canonical JSON, so equal content always gives equal bytes."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def record(
    db: sqlite3.Connection, actor: str, action: str, subject: str, **detail: str | int
) -> None:
    """Add an entry inside the caller's transaction, so action and record commit together."""
    if not db.in_transaction:
        raise RuntimeError("an audit entry must share the transaction of what it describes")
    last = db.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    seq, previous = (last[0] + 1, last[1]) if last else (1, START)
    row = (seq, AT, actor, action, subject, json.dumps(detail, sort_keys=True), previous)
    db.execute("INSERT INTO audit VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*row, digest(row)))


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute("SELECT * FROM audit ORDER BY seq").fetchall()


def checkpoint(db: sqlite3.Connection) -> Checkpoint:
    entries = rows(db)
    return Checkpoint(len(entries), entries[-1][-1] if entries else START)


def verify(db: sqlite3.Connection, trusted: Checkpoint | None = None) -> str | None:
    """Return what is wrong, or None. Without a checkpoint this only proves inner consistency."""
    previous, hashes = START, [START]
    for number, row in enumerate(rows(db), 1):
        *content, stored = row
        if row[0] != number:
            return f"entry {number} is missing"
        if row[6] != previous:
            return f"entry {number} doesn't follow entry {number - 1}"
        if digest(content) != stored:
            return f"entry {number} was changed"
        previous = stored
        hashes.append(stored)
    if trusted is not None:
        if len(hashes) - 1 < trusted.count:
            return f"only {len(hashes) - 1} entries left, the checkpoint saw {trusted.count}"
        if hashes[trusted.count] != trusted.hash:
            return f"history up to entry {trusted.count} differs from the checkpoint"
    return None
