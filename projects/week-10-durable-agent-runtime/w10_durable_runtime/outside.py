"""The world outside the runtime: a supplier, a message service and a paid model.

It has its own database file, because a real supplier would not share your transactions. That
gap is the reason for the outbox and for idempotency keys.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, payload TEXT, response TEXT);
CREATE TABLE IF NOT EXISTS effects (id INTEGER PRIMARY KEY, kind TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""


class Temporary(Exception):
    """Try again later: a timeout, a rate limit, a restart."""


class Permanent(Exception):
    """Trying again can't help."""


class Outside:
    def __init__(self, path: Path, idempotent: bool = True, failures: int = 0) -> None:
        """`failures` makes that many first requests fail, counted across processes."""
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self.db.executescript(SCHEMA)
        self.idempotent, self.failures = idempotent, failures

    def request(self, key: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Do the work once for each key. A repeated key gets the first answer back."""
        if self._count("requests") <= self.failures:
            raise Temporary("the supplier is restarting")
        body = json.dumps(payload, sort_keys=True)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.idempotent:
                row = self.db.execute(
                    "SELECT payload, response FROM seen WHERE key = ?", (key,)
                ).fetchone()
                if row and row[0] != body:
                    raise Permanent(f"key {key} was used for a different request")
                if row:
                    return json.loads(row[1])
            done = self.db.execute(
                "INSERT INTO effects (kind, payload) VALUES (?, ?)", (kind, body)
            )
            response = {"number": done.lastrowid}
            # The effect and its key are saved together. Saved apart, a crash between the two
            # would bring the duplicate back.
            self.db.execute(
                "INSERT OR IGNORE INTO seen VALUES (?, ?, ?)", (key, body, json.dumps(response))
            )
            return response
        finally:
            self.db.execute("COMMIT")

    def choose_part(self, options: list[dict[str, Any]], rejected: list[str]) -> str:
        """A rule-based stand-in for a model call. It likes cheap parts and ignores the size."""
        self._count("model calls")
        left = [o for o in options if o["part"] not in rejected]
        if not left:
            raise Permanent("no part left to try")
        return min(left, key=lambda o: o["cents"])["part"]

    def _count(self, name: str) -> int:
        return self.db.execute(
            """INSERT INTO counters VALUES (?, 1)
               ON CONFLICT (name) DO UPDATE SET n = n + 1 RETURNING n""",
            (name,),
        ).fetchone()[0]

    def total(self, name: str) -> int:
        row = self.db.execute("SELECT n FROM counters WHERE name = ?", (name,)).fetchone()
        return row[0] if row else 0

    def effects(self, kind: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT payload FROM effects WHERE kind = ? ORDER BY id", (kind,))
        return [json.loads(r[0]) for r in rows]
