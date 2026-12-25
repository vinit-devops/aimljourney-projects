"""Search and vector stores, each in its own file, both derived from the tickets table.

Every derived row records where it came from: the ticket, its version and the code that made it.
That lineage is what makes checking and rebuilding possible.
"""

import hashlib
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .data import connect, head

DIMENSIONS = 64


@lru_cache(maxsize=4096)
def _bucket(word: str) -> int:
    return int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest()) % DIMENSIONS


def embed(text: str) -> np.ndarray:
    """A stand-in for an embedding model: counts of hashed words. It knows no synonyms."""
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    for word in re.findall(r"[a-z]+", text.lower()):
        vector[_bucket(word)] += 1
    return vector / max(float(np.linalg.norm(vector)), 1.0)


@dataclass(frozen=True)
class Drift:
    missing: int
    stale: int
    orphaned: int
    old_code: int

    @property
    def clean(self) -> bool:
        return not (self.missing or self.stale or self.orphaned or self.old_code)


class Projection:
    """Shared machinery: position in the change log, lineage, drift check, rebuild."""

    made_by = "base"
    payload_table = ""

    def __init__(self, path: Path) -> None:
        self.db = connect(path)
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS meta (live INTEGER NOT NULL, position INTEGER NOT NULL);"
            "INSERT INTO meta SELECT 1, 0 WHERE NOT EXISTS (SELECT 1 FROM meta);"
        )
        self._create(self.live)

    @property
    def live(self) -> int:
        return self.db.execute("SELECT live FROM meta").fetchone()[0]

    @property
    def position(self) -> int:
        return self.db.execute("SELECT position FROM meta").fetchone()[0]

    def _create(self, generation: int) -> None:
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS lineage_{generation} (ticket_id INTEGER PRIMARY KEY,"
            " tenant TEXT NOT NULL, version INTEGER NOT NULL, made_by TEXT NOT NULL)"
        )
        self.db.execute(self.payload_table.format(generation))

    def _write(self, generation: int, row: sqlite3.Row) -> None:
        raise NotImplementedError

    def _refresh(self, source: sqlite3.Connection, generation: int, ticket_id: int) -> None:
        """Copy the ticket as it is now. Reading current state makes repeats harmless."""
        self.db.execute(f"DELETE FROM payload_{generation} WHERE rowid = ?", (ticket_id,))  # noqa: S608
        self.db.execute(f"DELETE FROM lineage_{generation} WHERE ticket_id = ?", (ticket_id,))  # noqa: S608
        row = source.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is not None:
            self._write(generation, row)
            self.db.execute(
                f"INSERT INTO lineage_{generation} VALUES (?, ?, ?, ?)",  # noqa: S608
                (ticket_id, row["tenant"], row["version"], self.made_by),
            )

    def _follow(self, source: sqlite3.Connection, generation: int, start: int) -> int:
        """Apply changes after `start`. Returns the new position."""
        rows = source.execute("SELECT seq, ticket_id FROM changes WHERE seq > ?", (start,))
        latest = {row["ticket_id"]: row["seq"] for row in rows}  # one refresh per ticket is enough
        for ticket_id in latest:
            self._refresh(source, generation, ticket_id)
        return max(latest.values(), default=start)

    def sync(self, source: sqlite3.Connection) -> int:
        """Rows and position commit together, so a crash repeats work but never skips it."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            before = self.position
            after = self._follow(source, self.live, before)
            self.db.execute("UPDATE meta SET position = ?", (after,))
        return after - before

    def lag(self, source: sqlite3.Connection) -> int:
        return head(source) - self.position

    def drift(self, source: sqlite3.Connection) -> Drift:
        truth = {r["id"]: r["version"] for r in source.execute("SELECT id, version FROM tickets")}
        rows = self.db.execute(f"SELECT * FROM lineage_{self.live}").fetchall()  # noqa: S608
        have = {r["ticket_id"]: r["version"] for r in rows}
        return Drift(
            missing=len(truth.keys() - have.keys()),
            stale=sum(have[i] != truth[i] for i in truth.keys() & have.keys()),
            orphaned=len(have.keys() - truth.keys()),
            old_code=sum(r["made_by"] != self.made_by for r in rows),
        )

    def rebuild(
        self, source: sqlite3.Connection, meanwhile: Callable[[], None] | None = None
    ) -> int:
        """Fill a second generation while the first keeps answering, then switch in one step."""
        old, new = self.live, self.live + 1
        start = head(source)  # noted first: anything that changes during the copy is replayed
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._create(new)
            for row in source.execute("SELECT id FROM tickets").fetchall():
                self._refresh(source, new, row["id"])
        if meanwhile:
            meanwhile()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            position = self._follow(source, new, start)
            self.db.execute("UPDATE meta SET live = ?, position = ?", (new, position))
            self.db.execute(f"DROP TABLE payload_{old}")
            self.db.execute(f"DROP TABLE lineage_{old}")
        return new

    def scrub(self) -> None:
        self.db.execute("VACUUM")

    def close(self) -> None:
        self.db.close()


class SearchStore(Projection):
    made_by = "search-v1"
    payload_table = "CREATE VIRTUAL TABLE IF NOT EXISTS payload_{} USING fts5(subject, body)"

    def _write(self, generation: int, row: sqlite3.Row) -> None:
        self.db.execute(
            f"INSERT INTO payload_{generation} (rowid, subject, body) VALUES (?, ?, ?)",  # noqa: S608
            (row["id"], row["subject"], row["body"]),
        )

    def find(self, tenant: str, query: str, limit: int) -> list[int]:
        words = re.findall(r"[a-z]+", query.lower())
        rows = self.db.execute(
            f"SELECT l.ticket_id FROM payload_{self.live} p JOIN lineage_{self.live} l"  # noqa: S608
            f" ON l.ticket_id = p.rowid WHERE payload_{self.live} MATCH ? AND l.tenant = ?"
            " ORDER BY round(p.rank, 6), l.ticket_id LIMIT ?",
            (" OR ".join(f'"{w}"' for w in words) or '""', tenant, limit),
        )
        return [row["ticket_id"] for row in rows]

    def scrub(self) -> None:
        # FTS5 marks a deleted row and keeps its words until segments merge. Force the merge.
        name = f"payload_{self.live}"
        self.db.execute(f"INSERT INTO {name} ({name}) VALUES ('optimize')")  # noqa: S608
        super().scrub()


class VectorStore(Projection):
    made_by = "hashed-words-64"
    payload_table = (
        "CREATE TABLE IF NOT EXISTS payload_{} (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL,"
        " vector BLOB NOT NULL)"
    )

    def _create(self, generation: int) -> None:
        super()._create(generation)
        self.db.execute(
            f"CREATE INDEX IF NOT EXISTS by_tenant_{generation} ON payload_{generation} (tenant)"
        )

    def _write(self, generation: int, row: sqlite3.Row) -> None:
        self.db.execute(
            f"INSERT INTO payload_{generation} VALUES (?, ?, ?)",  # noqa: S608
            (row["id"], row["tenant"], embed(f"{row['subject']} {row['body']}").tobytes()),
        )

    def _nearest(self, rows: list[sqlite3.Row], query: str, limit: int) -> list[sqlite3.Row]:
        if not rows:
            return []
        matrix = np.frombuffer(b"".join(r["vector"] for r in rows), np.float32)
        scores = np.round(matrix.reshape(-1, DIMENSIONS) @ embed(query), 4)
        order = np.lexsort((np.array([r["id"] for r in rows]), -scores))
        return [rows[i] for i in order[:limit]]

    def find(self, tenant: str, query: str, limit: int) -> tuple[list[int], int]:
        """Read one tenant's partition. Returns the ids and how many vectors were compared."""
        rows = self.db.execute(
            f"SELECT * FROM payload_{self.live} WHERE tenant = ?",  # noqa: S608
            (tenant,),
        ).fetchall()
        return [r["id"] for r in self._nearest(rows, query, limit)], len(rows)

    def find_then_filter(self, tenant: str, query: str, limit: int) -> tuple[list[int], int]:
        """The tempting version: take the global top results, then drop other tenants' rows."""
        rows = self.db.execute(f"SELECT * FROM payload_{self.live}").fetchall()  # noqa: S608
        best = self._nearest(rows, query, limit)
        return [r["id"] for r in best if r["tenant"] == tenant], len(rows)


def hybrid(
    source: sqlite3.Connection,
    search: SearchStore,
    vectors: VectorStore,
    tenant: str,
    query: str,
    limit: int = 5,
) -> tuple[list[sqlite3.Row], int]:
    """Merge both lists by rank, then let the source of truth decide what may be shown."""
    scores: dict[int, float] = {}
    for found in (search.find(tenant, query, 20), vectors.find(tenant, query, 20)[0]):
        for place, ticket_id in enumerate(found):
            scores[ticket_id] = scores.get(ticket_id, 0) + 1 / (60 + place)
    ranked = sorted(scores, key=lambda i: (-round(scores[i], 9), i))[:limit]
    # Derived stores lag. This read drops deleted tickets and returns today's text.
    rows = [
        source.execute(
            "SELECT id, subject, body FROM tickets WHERE id = ? AND tenant = ?", (i, tenant)
        ).fetchone()
        for i in ranked
    ]
    kept = [row for row in rows if row is not None]
    return kept, len(rows) - len(kept)
