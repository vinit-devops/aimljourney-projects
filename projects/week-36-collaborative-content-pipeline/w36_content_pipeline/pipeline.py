"""Versions, a job queue and a word index in SQLite. Deleting wins over everything in flight."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .media import Reading, read_audio, read_image
from .storage import Blobs

TABLES = """
CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, version INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS versions(
  document TEXT NOT NULL REFERENCES documents(id), version INTEGER NOT NULL,
  kind TEXT NOT NULL, blob TEXT NOT NULL, text TEXT, confidence REAL,
  PRIMARY KEY(document, version));
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, document TEXT NOT NULL, version INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
  leased_until REAL NOT NULL DEFAULT 0, error TEXT);
CREATE TABLE IF NOT EXISTS words(
  word TEXT NOT NULL, document TEXT NOT NULL, version INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS words_by_word ON words(word);
"""
MAX_ATTEMPTS = 3


class Conflict(Exception):
    """Somebody saved a newer version, or the document is gone."""


@dataclass(frozen=True)
class Job:
    id: int
    document: str
    version: int
    attempt: int  # Doubles as a claim ticket: a later claim makes this one worthless.


@dataclass(frozen=True)
class Hit:
    document: str
    version: int
    text: str
    confidence: float


def read_text(data: bytes) -> Reading:
    return Reading(data.decode("utf-8"), 1.0)


READERS: dict[str, Callable[[bytes], Reading]] = {
    "text": read_text,
    "image": read_image,
    "audio": read_audio,
}


class Pipeline:
    def __init__(
        self, path: Path | str, blobs: Blobs, clock: Callable[[], float], lease: float = 60
    ) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript(TABLES)
        self.blobs, self.clock, self.lease = blobs, clock, lease

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def save(self, document: str, kind: str, data: bytes, expected: int = 0) -> int:
        """Add a version on top of the one you read. `expected=0` creates the document."""
        if kind not in READERS:
            raise ValueError(f"unknown kind {kind!r}")
        # Blob first. A crash now leaves an unused file, never a version without its content.
        blob = self.blobs.put(data)
        with self._transaction():
            row = self.db.execute(
                "SELECT version, deleted FROM documents WHERE id = ?", (document,)
            ).fetchone()
            current, deleted = row or (0, 0)
            if deleted:
                raise Conflict(f"{document} was deleted")
            if current != expected:
                raise Conflict(f"{document} is at version {current}, you started from {expected}")
            self.db.execute(
                "INSERT INTO documents(id, version) VALUES (?, 1)"
                " ON CONFLICT(id) DO UPDATE SET version = version + 1",
                (document,),
            )
            self.db.execute(
                "INSERT INTO versions(document, version, kind, blob) VALUES (?, ?, ?, ?)",
                (document, current + 1, kind, blob),
            )
            self.db.execute(
                "INSERT INTO jobs(document, version) VALUES (?, ?)", (document, current + 1)
            )
        return current + 1

    def restore(self, document: str, version: int, expected: int) -> int:
        """Going back adds a version. History stays as it happened."""
        kind, blob = self._version(document, version)
        return self.save(document, kind, self.blobs.get(blob), expected)

    def _version(self, document: str, version: int) -> tuple[str, str]:
        row = self.db.execute(
            "SELECT kind, blob FROM versions WHERE document = ? AND version = ?",
            (document, version),
        ).fetchone()
        if row is None:
            raise KeyError(f"{document} version {version}")
        return row

    def delete(self, document: str) -> None:
        """Gone from search at once. The row stays as a tombstone, so late work can't undo it."""
        with self._transaction():
            self.db.execute("UPDATE documents SET deleted = 1 WHERE id = ?", (document,))
            self.db.execute("DELETE FROM words WHERE document = ?", (document,))
            self.db.execute("UPDATE versions SET text = NULL WHERE document = ?", (document,))
            self.db.execute(
                "UPDATE jobs SET state = 'cancelled' WHERE document = ?"
                " AND state IN ('queued', 'running')",
                (document,),
            )

    def purge(self) -> int:
        """Remove file contents that no living document uses. Run it when no upload is under way."""
        rows = self.db.execute(
            "SELECT blob FROM versions JOIN documents ON id = document WHERE deleted = 0"
        )
        unused = self.blobs.keys() - {blob for (blob,) in rows}
        for key in unused:
            self.blobs.delete(key)
        return len(unused)

    def claim(self) -> Job | None:
        """Take the oldest waiting job, or one whose worker went silent."""
        now = self.clock()
        with self._transaction():
            row = self.db.execute(
                "SELECT id, document, version, attempts FROM jobs WHERE state = 'queued'"
                " OR (state = 'running' AND leased_until <= ?) ORDER BY id LIMIT 1",
                (now,),
            ).fetchone()
            if row is None:
                return None
            job = Job(row[0], row[1], row[2], row[3] + 1)
            if job.attempt > MAX_ATTEMPTS:
                self.db.execute(
                    "UPDATE jobs SET state = 'failed', error = 'worker lost' WHERE id = ?",
                    (job.id,),
                )
                return None
            self.db.execute(
                "UPDATE jobs SET state = 'running', attempts = ?, leased_until = ? WHERE id = ?",
                (job.attempt, now + self.lease, job.id),
            )
        return job

    def extract(self, job: Job) -> Reading:
        kind, blob = self._version(job.document, job.version)
        return READERS[kind](self.blobs.get(blob))

    def finish(self, job: Job, reading: Reading) -> bool:
        """Publish a result, unless the world moved on while the worker was reading."""
        with self._transaction():
            updated = self.db.execute(
                "UPDATE jobs SET state = 'done'"
                " WHERE id = ? AND state = 'running' AND attempts = ?",
                (job.id, job.attempt),
            )
            if updated.rowcount == 0:
                return False  # Deleted, or another worker took over.
            self.db.execute(
                "UPDATE versions SET text = ?, confidence = ? WHERE document = ? AND version = ?",
                (reading.text, reading.confidence, job.document, job.version),
            )
            self.db.executemany(
                "INSERT INTO words VALUES (?, ?, ?)",
                [(w, job.document, job.version) for w in set(reading.text.upper().split())],
            )
        return True

    def work(self) -> bool:
        """Handle one job. Bad files fail for good after a few tries and don't block the queue."""
        job = self.claim()
        if job is None:
            return False
        try:
            reading = self.extract(job)
        except (ValueError, KeyError) as exc:
            state = "failed" if job.attempt >= MAX_ATTEMPTS else "queued"
            with self._transaction():
                self.db.execute(
                    "UPDATE jobs SET state = ?, error = ? WHERE id = ? AND attempts = ?"
                    " AND state = 'running'",
                    (state, str(exc), job.id, job.attempt),
                )
            return True
        self.finish(job, reading)
        return True

    def drain(self) -> None:
        while self.work():
            pass

    def search(self, word: str) -> list[Hit]:
        """Newest version that has been read, for living documents only."""
        rows = self.db.execute(
            "SELECT w.document, w.version, v.text, v.confidence FROM words w"
            " JOIN documents d ON d.id = w.document"
            " JOIN versions v ON v.document = w.document AND v.version = w.version"
            " WHERE w.word = ? AND d.deleted = 0 AND w.version = ("
            "   SELECT MAX(version) FROM versions WHERE document = w.document AND text IS NOT NULL)"
            " ORDER BY w.document",
            (word.upper(),),
        )
        return [Hit(*row) for row in rows]

    def jobs(self) -> list[tuple[str, int, str, int, str | None]]:
        return self.db.execute(
            "SELECT document, version, state, attempts, error FROM jobs ORDER BY id"
        ).fetchall()
