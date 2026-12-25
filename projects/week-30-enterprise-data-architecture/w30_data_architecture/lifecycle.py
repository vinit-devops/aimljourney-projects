"""Retention and deletion that reach every store, including one restored from a backup."""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .data import connect
from .projections import Projection


class OnHold(Exception):
    """The law requires this data to be kept for now."""


@dataclass
class Estate:
    """Every place that holds customer data. A store missing from here will be forgotten."""

    source: sqlite3.Connection
    projections: list[Projection]
    ledger: sqlite3.Connection
    files: list[Path] = field(default_factory=list)


def open_ledger(path: Path) -> sqlite3.Connection:
    """Which customers were erased, by id only. Lives outside the backups it has to correct."""
    db = connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS erased (customer_id INTEGER PRIMARY KEY, day INTEGER)")
    return db


def _delete_tickets(source: sqlite3.Connection, where: str, value: int) -> int:
    chosen = f"SELECT id FROM tickets WHERE {where}"  # noqa: S608
    source.execute(f"DELETE FROM comments WHERE ticket_id IN ({chosen})", (value,))  # noqa: S608
    return source.execute(f"DELETE FROM tickets WHERE {where}", (value,)).rowcount  # noqa: S608


def _erase_from_source(source: sqlite3.Connection, customer_id: int) -> int:
    with source:
        source.execute("BEGIN IMMEDIATE")
        count = _delete_tickets(source, "customer_id = ?", customer_id)
        source.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
    return count


def erase_customer(estate: Estate, customer_id: int, day: int) -> int:
    row = estate.source.execute(
        "SELECT legal_hold FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if row and row["legal_hold"]:
        raise OnHold(f"customer {customer_id} is under a legal hold")
    # Written first: if we crash here, repeating the request finishes the job.
    estate.ledger.execute("INSERT OR IGNORE INTO erased VALUES (?, ?)", (customer_id, day))
    count = _erase_from_source(estate.source, customer_id)
    propagate(estate)
    return count


def propagate(estate: Estate) -> None:
    for projection in estate.projections:
        projection.sync(estate.source)
        projection.scrub()
    estate.source.execute("VACUUM")


def expire(estate: Estate, today: int, keep_days: int) -> int:
    """Remove tickets closed longer ago than the retention period, except those on hold."""
    free = "closed_day < ? AND customer_id NOT IN (SELECT id FROM customers WHERE legal_hold)"
    with estate.source:
        estate.source.execute("BEGIN IMMEDIATE")
        count = _delete_tickets(estate.source, free, today - keep_days)
    propagate(estate)
    return count


def restore(backup: Path, target: Path, ledger: sqlite3.Connection) -> tuple[Path, int]:
    """A backup brings erased people back. Erase them again before anyone can read it."""
    old, new = connect(backup), connect(target)
    old.backup(new)
    old.close()
    removed = 0
    for row in ledger.execute("SELECT customer_id FROM erased").fetchall():
        removed += _erase_from_source(new, row["customer_id"])
    new.execute("VACUUM")
    new.close()
    return target, removed


def files_containing(files: list[Path], text: str) -> list[str]:
    """Look for the bytes on disk, because a query can't show what a DELETE left behind."""
    return [path.name for path in files if text.lower().encode() in path.read_bytes().lower()]
