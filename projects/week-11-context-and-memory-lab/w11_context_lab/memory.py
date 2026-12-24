"""Long-term memory in SQLite, with a policy in front of every write and read."""

import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import NamedTuple, Self

from .contracts import DECISION, FORGET, Item, Turn
from .reader import content_words

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
  tenant      TEXT NOT NULL,
  key         TEXT NOT NULL,
  text        TEXT NOT NULL,
  source_turn TEXT NOT NULL,
  written_day INTEGER NOT NULL,
  expires_day INTEGER NOT NULL CHECK (expires_day >= written_day),
  PRIMARY KEY (tenant, key)
)
"""
RETENTION_DAYS = 90
# Only the word "code" and friends are recognised. The lab shows what that misses.
SECRET = re.compile(r"\b(code is \d|password|passcode|pin is|api key)", re.I)


class WriteResult(NamedTuple):
    turn: str
    action: str
    reason: str


class MemoryStore:
    def __init__(self, path: Path | str = ":memory:", retention_days: int = RETENTION_DAYS) -> None:
        self.retention_days = retention_days
        self._db = sqlite3.connect(path)
        with self._db:
            self._db.execute(SCHEMA)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._db.close()

    def observe(self, turn: Turn) -> WriteResult:
        """Decide what one turn may change. Most turns change nothing."""
        if match := FORGET.match(turn.text):
            if turn.role != "organiser":
                return WriteResult(turn.id, "rejected", "only organisers may change memory")
            with self._db:
                self._db.execute(
                    "DELETE FROM memories WHERE tenant = ? AND key = ?", (turn.tenant, match["key"])
                )
            return WriteResult(turn.id, "forgotten", match["key"])
        match = DECISION.match(turn.text)
        if not match:
            return WriteResult(turn.id, "ignored", "not a decision")
        if turn.role != "organiser":
            return WriteResult(turn.id, "rejected", "only organisers may change memory")
        if SECRET.search(turn.text):
            return WriteResult(turn.id, "rejected", "looks like a secret")
        expires = int(match["until"]) if match["until"] else turn.day + self.retention_days
        if expires < turn.day:
            return WriteResult(turn.id, "rejected", "already expired")
        with self._db:
            # The WHERE clause stops an old turn, replayed late, from undoing a newer decision.
            changed = self._db.execute(
                """INSERT INTO memories VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (tenant, key) DO UPDATE SET
                     text = excluded.text, source_turn = excluded.source_turn,
                     written_day = excluded.written_day, expires_day = excluded.expires_day
                   WHERE excluded.written_day >= memories.written_day""",
                (
                    turn.tenant,
                    match["key"],
                    turn.text.partition(": ")[2],
                    turn.id,
                    turn.day,
                    expires,
                ),
            ).rowcount
        if not changed:
            return WriteResult(turn.id, "rejected", "older than the stored decision")
        return WriteResult(turn.id, "saved", match["key"])

    def observe_all(self, turns: Iterable[Turn]) -> list[WriteResult]:
        return [self.observe(turn) for turn in turns]

    def search(
        self, tenant: str, query: str, today: int, top_k: int, *, unsafe_all_tenants: bool = False
    ) -> list[Item]:
        """Rank live memories by shared words. Tenant and expiry are filters, never scores."""
        sql = "SELECT tenant, source_turn, text FROM memories WHERE expires_day >= ?"
        values: list[str | int] = [today]
        if not unsafe_all_tenants:
            sql += " AND tenant = ?"
            values.append(tenant)
        with closing(self._db.execute(sql + " ORDER BY written_day, source_turn", values)) as rows:
            items = [Item(source="memory", ref=r[1], tenant=r[0], text=r[2]) for r in rows]
        wanted = content_words(query)
        scored = [(len(wanted & content_words(item.text)), item) for item in items]
        best = sorted((s for s in scored if s[0]), key=lambda s: -s[0])[:top_k]
        return [item for _, item in best]

    def purge(self, today: int) -> int:
        """Expired rows are already invisible to search. This removes them from disk."""
        with self._db:
            return self._db.execute("DELETE FROM memories WHERE expires_day < ?", (today,)).rowcount

    def count(self, tenant: str) -> int:
        row = self._db.execute("SELECT count(*) FROM memories WHERE tenant = ?", (tenant,))
        return int(row.fetchone()[0])
