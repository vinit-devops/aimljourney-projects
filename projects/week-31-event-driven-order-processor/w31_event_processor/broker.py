"""A small log broker in SQLite, shaped like Kafka: topics, partitions, offsets, groups.

It promises what a real one promises and no more. Records within a partition keep their order.
A record is redelivered until its group commits. Publishing twice stores two records.
"""

import sqlite3
import zlib
from dataclasses import dataclass
from pathlib import Path


def open_db(path: Path, schema: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    # These settings survive a killed process, which is what we test. Surviving a power cut needs
    # synchronous = FULL, because an offset must never reach the disk before the work it covers.
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = NORMAL")
    db.executescript(schema)
    return db


@dataclass(frozen=True)
class Record:
    topic: str
    partition: int
    offset: int
    key: str
    body: str


class Broker:
    def __init__(self, path: Path, partitions: int = 4) -> None:
        self.partitions = partitions
        self.db = open_db(
            path,
            """
            CREATE TABLE IF NOT EXISTS log (topic TEXT, partition INTEGER, position INTEGER,
              key TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (topic, partition, position));
            CREATE TABLE IF NOT EXISTS offsets (consumer TEXT, topic TEXT, partition INTEGER,
              next INTEGER NOT NULL, PRIMARY KEY (consumer, topic, partition));
            """,
        )

    def partition_of(self, key: str) -> int:
        """The same key always lands in the same lane. Python's hash() changes between runs."""
        return zlib.crc32(key.encode()) % self.partitions

    def publish(self, topic: str, key: str, body: str) -> int:
        lane = self.partition_of(key)
        row = self.db.execute(
            "INSERT INTO log SELECT ?, ?, coalesce(max(position), -1) + 1, ?, ? FROM log"
            " WHERE topic = ? AND partition = ? RETURNING position",
            (topic, lane, key, body, topic, lane),
        ).fetchone()
        return row[0]

    def _next(self, consumer: str, topic: str, lane: int) -> int:
        row = self.db.execute(
            "SELECT next FROM offsets WHERE consumer = ? AND topic = ? AND partition = ?",
            (consumer, topic, lane),
        ).fetchone()
        return row[0] if row else 0

    def poll(self, consumer: str, topic: str, lane: int, limit: int = 20) -> list[Record]:
        rows = self.db.execute(
            "SELECT * FROM log WHERE topic = ? AND partition = ? AND position >= ?"
            " ORDER BY position LIMIT ?",
            (topic, lane, self._next(consumer, topic, lane), limit),
        )
        return [Record(*row) for row in rows]

    def commit(self, consumer: str, record: Record) -> None:
        """Acknowledge everything up to and including this record."""
        self.db.execute(
            "INSERT OR REPLACE INTO offsets VALUES (?, ?, ?, ?)",
            (consumer, record.topic, record.partition, record.offset + 1),
        )

    def lag(self, consumer: str, topic: str) -> int:
        ends = self.db.execute(
            "SELECT partition, max(position) + 1 AS size FROM log WHERE topic = ?"
            " GROUP BY partition",
            (topic,),
        )
        return sum(r["size"] - self._next(consumer, topic, r["partition"]) for r in ends)

    def everything(self, topic: str | None = None) -> list[Record]:
        rows = self.db.execute("SELECT * FROM log ORDER BY topic, partition, position").fetchall()
        return [Record(*row) for row in rows if topic in (None, row["topic"])]
