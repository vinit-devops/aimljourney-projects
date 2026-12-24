"""Shared state in SQLite: rate limits, budgets, idempotency keys and the response cache.

Every decision that depends on a number and then changes it runs inside one BEGIN IMMEDIATE
transaction. SQLite lets a single writer in at a time, so two gateway processes using the same
file cannot both spend the last cent. The calls are short and block the event loop on purpose:
a settlement must not be interrupted when a client disconnects.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, amount INTEGER NOT NULL CHECK (amount >= 0),
  state TEXT NOT NULL CHECK (state IN ('held', 'settled', 'estimated', 'unclear')),
  expires REAL NOT NULL);
CREATE INDEX IF NOT EXISTS entries_by_tenant ON entries (tenant);
CREATE TABLE IF NOT EXISTS buckets (tenant TEXT PRIMARY KEY, tokens REAL, updated REAL);
CREATE TABLE IF NOT EXISTS replays (
  tenant TEXT, key TEXT, entry TEXT, digest TEXT, response TEXT, PRIMARY KEY (tenant, key));
CREATE TABLE IF NOT EXISTS cache (
  tenant TEXT, digest TEXT, response TEXT, expires REAL, PRIMARY KEY (tenant, digest));
"""
Opened = Literal["held", "over_budget", "in_progress", "key_reused"]


class Ledger:
    def __init__(self, path: Path) -> None:
        self._path = path
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        # isolation_level=None: this module starts and ends every transaction itself.
        return sqlite3.connect(self._path, timeout=30, isolation_level=None)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def take_token(self, tenant: str, size: int, refill: float, now: float) -> float:
        """Take one request from the bucket. Returns 0, or the seconds until one is available."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT tokens, updated FROM buckets WHERE tenant = ?", (tenant,)
            ).fetchone()
            tokens = min(size, row[0] + (now - row[1]) * refill) if row else float(size)
            wait = 0.0 if tokens >= 1 else (1 - tokens) / refill
            db.execute(
                "INSERT OR REPLACE INTO buckets VALUES (?, ?, ?)",
                (tenant, tokens if wait else tokens - 1, now),
            )
            return wait

    def open(
        self,
        entry: str,
        tenant: str,
        hold: int,
        limit: int,
        expires: float,
        key: str | None,
        digest: str,
    ) -> Opened | str:
        """Claim the idempotency key and reserve the money, both or neither.

        Returns a state, or the stored response when this key has already been answered.
        """
        with self._transaction() as db:
            if key:
                row = db.execute(
                    "SELECT digest, response FROM replays WHERE tenant = ? AND key = ?",
                    (tenant, key),
                ).fetchone()
                if row:
                    if row[0] != digest:
                        return "key_reused"
                    return row[1] or "in_progress"
            if self._used(db, tenant) + hold > limit:
                return "over_budget"
            db.execute(
                "INSERT INTO entries VALUES (?, ?, ?, 'held', ?)", (entry, tenant, hold, expires)
            )
            if key:
                db.execute(
                    "INSERT INTO replays VALUES (?, ?, ?, ?, NULL)", (tenant, key, entry, digest)
                )
            return "held"

    def extend(self, entry: str, tenant: str, hold: int, limit: int) -> bool:
        """Raise a reservation, if the budget allows it."""
        with self._transaction() as db:
            (held,) = db.execute("SELECT amount FROM entries WHERE id = ?", (entry,)).fetchone()
            if hold > held and self._used(db, tenant) - held + hold > limit:
                return False
            db.execute("UPDATE entries SET amount = ? WHERE id = ?", (max(hold, held), entry))
            return True

    def settle(
        self, entry: str, amount: int, *, estimated: bool = False, response: str | None = None
    ) -> None:
        """Replace the reservation with the real cost. Without a response the key is freed."""
        with self._transaction() as db:
            db.execute(
                "UPDATE entries SET amount = ?, state = ? WHERE id = ?",
                (amount, "estimated" if estimated else "settled", entry),
            )
            if response is None:
                db.execute("DELETE FROM replays WHERE entry = ?", (entry,))
            else:
                db.execute("UPDATE replays SET response = ? WHERE entry = ?", (response, entry))

    def sweep(self, now: float) -> int:
        """Handle reservations left by a crash. The provider may still bill them, so keep the
        amount and mark it for a person to compare with the invoice."""
        with self._transaction() as db:
            stale = db.execute(
                "UPDATE entries SET state = 'unclear' WHERE state = 'held' AND expires <= ?"
                " RETURNING id",
                (now,),
            ).fetchall()
            db.executemany("DELETE FROM replays WHERE entry = ? AND response IS NULL", stale)
            return len(stale)

    @staticmethod
    def _used(db: sqlite3.Connection, tenant: str) -> int:
        query = "SELECT COALESCE(SUM(amount), 0) FROM entries WHERE tenant = ?"
        return db.execute(query, (tenant,)).fetchone()[0]

    def usage(self, tenant: str) -> dict[str, int]:
        with closing(self._connect()) as db:
            query = "SELECT state, SUM(amount) FROM entries WHERE tenant = ? GROUP BY state"
            return dict(db.execute(query, (tenant,)).fetchall())

    def cached(self, tenant: str, digest: str, now: float) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT response FROM cache WHERE tenant = ? AND digest = ? AND expires > ?",
                (tenant, digest, now),
            ).fetchone()
            return row[0] if row else None

    def remember(self, tenant: str, digest: str, response: str, expires: float) -> None:
        with self._transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?)",
                (tenant, digest, response, expires),
            )
