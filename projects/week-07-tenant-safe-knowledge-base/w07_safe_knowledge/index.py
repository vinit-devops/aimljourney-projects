"""The search index: a disposable copy of the source, plus a cache of search results.

Chunks, access entries and cached results live in one SQLite file, so applying a change removes
every copy of the old version in one transaction.
"""

import re
import sqlite3
from collections import Counter
from pathlib import Path

from .contracts import digest
from .source import Snapshot, Source

SCHEMA = """
CREATE TABLE chunks (
  chunk_id INTEGER PRIMARY KEY, tenant TEXT, doc_id TEXT, version INTEGER, title TEXT,
  label TEXT, start INTEGER, end INTEGER, sha256 TEXT, length INTEGER, text TEXT);
CREATE INDEX chunk_doc ON chunks (tenant, doc_id);
CREATE TABLE terms (
  chunk_id INTEGER REFERENCES chunks ON DELETE CASCADE, term TEXT, tf INTEGER,
  PRIMARY KEY (chunk_id, term));
CREATE TABLE acl (tenant TEXT, doc_id TEXT, principal TEXT, effect TEXT);
CREATE INDEX acl_doc ON acl (tenant, doc_id);
CREATE TABLE manifest (tenant TEXT, doc_id TEXT, version INTEGER, PRIMARY KEY (tenant, doc_id));
CREATE TABLE cache (key TEXT PRIMARY KEY, tenant TEXT NOT NULL, hits TEXT NOT NULL);
"""
MAX_CHUNK = 220


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def chunk_spans(text: str) -> list[tuple[int, int]]:
    """Pack whole sentences into chunks and keep offsets, so a citation can be re-checked."""
    spans: list[tuple[int, int]] = []
    for match in re.finditer(r"\S.*?(?:[.!?](?=\s|$)|$)", text, flags=re.DOTALL):
        start, end = match.span()
        if spans and end - spans[-1][0] <= MAX_CHUNK:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return spans


class Index:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA secure_delete = ON")
        self.db.executescript(SCHEMA)

    def apply(self, snap: Snapshot) -> bool:
        """Replace one document. Safe to repeat, and safe when changes arrive out of order."""
        tenant, d = snap.tenant, snap.document
        key = (tenant, d.id)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT version FROM manifest WHERE tenant = ? AND doc_id = ?", key
            ).fetchone()
            if row and snap.version <= row[0]:
                self.db.execute("ROLLBACK")
                return False  # an older or repeated change; a tombstone also lands here
            self.db.execute("DELETE FROM chunks WHERE tenant = ? AND doc_id = ?", key)
            self.db.execute("DELETE FROM acl WHERE tenant = ? AND doc_id = ?", key)
            # The whole tenant's cache goes: a new document can change any search result, not
            # only the results that already contain this document.
            self.db.execute("DELETE FROM cache WHERE tenant = ?", (tenant,))
            if not snap.deleted:
                self._insert(snap)
            self.db.execute(
                "INSERT OR REPLACE INTO manifest VALUES (?, ?, ?)", (*key, snap.version)
            )
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")
        return True

    def _insert(self, snap: Snapshot) -> None:
        d = snap.document
        for start, end in chunk_spans(d.text):
            text = d.text[start:end]
            words = Counter(tokenize(f"{d.title} {text}"))
            row = (snap.tenant, d.id, snap.version, d.title, d.label, start, end)
            row += (digest(text), words.total(), text)
            cursor = self.db.execute(
                "INSERT INTO chunks VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row
            )
            rows = [(cursor.lastrowid, term, tf) for term, tf in words.items()]
            self.db.executemany("INSERT INTO terms VALUES (?, ?, ?)", rows)
        entries = [(p, "allow") for p in d.allow] + [(p, "deny") for p in d.deny]
        self.db.executemany(
            "INSERT INTO acl VALUES (?, ?, ?, ?)", [(snap.tenant, d.id, *e) for e in entries]
        )

    def epoch(self, tenant: str) -> int:
        """Grows with every applied change, because versions and the manifest never shrink."""
        sql = "SELECT coalesce(sum(version), 0) FROM manifest WHERE tenant = ?"
        return int(self.db.execute(sql, (tenant,)).fetchone()[0])

    def cached(self, key: str) -> str | None:
        row = self.db.execute("SELECT hits FROM cache WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def store(self, key: str, tenant: str, epoch: int, hits: str) -> bool:
        """Save a search result unless the index moved while it was being computed.

        Without the epoch check, a slow search could put deleted text back into the cache.
        """
        self.db.execute("BEGIN IMMEDIATE")
        current = self.epoch(tenant) == epoch
        if current:
            self.db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, tenant, hits))
        self.db.execute("COMMIT")
        return current

    def copies(self, tenant: str, doc_id: str) -> dict[str, int]:
        """The register of copies: how many rows in each store still hold this document."""
        queries = {
            "chunks": "SELECT count(*) FROM chunks WHERE tenant = ? AND doc_id = ?",
            "terms": "SELECT count(*) FROM terms JOIN chunks USING (chunk_id)"
            " WHERE tenant = ? AND doc_id = ?",
            "access entries": "SELECT count(*) FROM acl WHERE tenant = ? AND doc_id = ?",
            "cached hits": "SELECT count(*) FROM cache, json_each(cache.hits) h"
            " WHERE cache.tenant = ? AND json_extract(h.value, '$.doc_id') = ?",
        }
        return {
            name: self.db.execute(sql, (tenant, doc_id)).fetchone()[0]
            for name, sql in queries.items()
        }


def relay(source: Source, index: Index, limit: int | None = None) -> int:
    """Send pending outbox rows to the index, oldest first, and return how many were handled.

    An event only says "this document changed". The relay reads the document's current state, so
    two quick edits can't be applied in the wrong order. Marking a row done comes last: a crash
    before that line repeats the work, and `apply` makes the repeat harmless.
    """
    rows = source.db.execute(
        "SELECT seq, tenant, doc_id FROM outbox WHERE NOT done ORDER BY seq LIMIT ?",
        (-1 if limit is None else limit,),
    ).fetchall()
    for row in rows:
        index.apply(source.snapshot(row["tenant"], row["doc_id"]))
        source.db.execute("UPDATE outbox SET done = 1 WHERE seq = ?", (row["seq"],))
    return len(rows)
