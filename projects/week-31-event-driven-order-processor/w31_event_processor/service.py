"""What every service shares: inbox, per-key sequence, parking, outbox and dead letters.

The central rule: the business change, the inbox row and the outgoing messages commit in one
local transaction. The broker is another database, so its acknowledgement comes afterwards and
may be lost. That turns every crash into a duplicate, and the inbox makes duplicates harmless.
"""

import json
import random
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .broker import Broker, Record, open_db

Data = dict[str, str | int]
CrashHook = Callable[[str], None]
DEAD = "dead-letter"
MAX_ATTEMPTS = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox (event_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS expected (topic TEXT, key TEXT, next INTEGER, PRIMARY KEY (topic, key));
CREATE TABLE IF NOT EXISTS parked (topic TEXT, key TEXT, seq INTEGER, body TEXT,
  PRIMARY KEY (topic, key, seq));
CREATE TABLE IF NOT EXISTS attempts (topic TEXT, key TEXT, seq INTEGER, count INTEGER,
  PRIMARY KEY (topic, key, seq));
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, topic TEXT, key TEXT, body TEXT,
  sent INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS emitted (topic TEXT, key TEXT, last INTEGER, PRIMARY KEY (topic, key));
"""


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    type: str
    key: str
    seq: int = Field(ge=1)  # counts per topic and key, from the producer's own transaction
    data: Data = {}


class Transient(Exception):
    """Worth trying again: a timeout or an unavailable neighbour."""


def no_crash(_: str) -> None:
    return None


class Service:
    name = "service"
    topics: tuple[str, ...] = ()
    schema = ""

    def __init__(
        self, folder: Path, broker: Broker, crash: CrashHook = no_crash, safe: bool = True
    ) -> None:
        self.broker, self.crash, self.safe = broker, crash, safe
        self.db = open_db(folder / f"{self.name}.db", SCHEMA + self.schema)
        self.counts = {"applied": 0, "duplicate": 0, "parked": 0, "dead": 0}

    def handle(self, event: Event) -> None:
        raise NotImplementedError

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def emit(self, topic: str, kind: str, key: str, **data: str | int) -> None:
        """Queue a message inside the current transaction. `relay` sends it later."""
        seq = self.db.execute(
            "INSERT INTO emitted VALUES (?, ?, 1) ON CONFLICT DO UPDATE SET last = last + 1"
            " RETURNING last",
            (topic, key),
        ).fetchone()[0]
        event = Event(id=f"{topic}/{key}/{seq}", type=kind, key=key, seq=seq, data=data)
        self.db.execute(
            "INSERT INTO outbox (topic, key, body) VALUES (?, ?, ?)",
            (topic, key, event.model_dump_json()),
        )

    def relay(self, chaos: random.Random | None = None) -> int:
        """Publish waiting messages. Chaos repeats and shuffles them, as retries do."""
        rows = self.db.execute("SELECT * FROM outbox WHERE sent = 0 ORDER BY id").fetchall()
        if chaos:
            rows += [row for row in rows if chaos.random() < 0.3]
            chaos.shuffle(rows)
        for row in rows:
            self.broker.publish(row["topic"], row["key"], row["body"])
            self.crash(f"{self.name}:after_publish")
            self.db.execute("UPDATE outbox SET sent = 1 WHERE id = ?", (row["id"],))
        return len(rows)

    def _apply(self, topic: str, event: Event) -> str:
        with self._transaction() as db:
            if self.safe:
                if db.execute("SELECT 1 FROM inbox WHERE event_id = ?", (event.id,)).fetchone():
                    return "duplicate"
                row = db.execute(
                    "SELECT next FROM expected WHERE topic = ? AND key = ?", (topic, event.key)
                ).fetchone()
                if event.seq > (row["next"] if row else 1):
                    db.execute(
                        "INSERT OR IGNORE INTO parked VALUES (?, ?, ?, ?)",
                        (topic, event.key, event.seq, event.model_dump_json()),
                    )
                    return "parked"
                db.execute("INSERT INTO inbox VALUES (?)", (event.id,))
                db.execute(
                    "INSERT OR REPLACE INTO expected VALUES (?, ?, ?)",
                    (topic, event.key, event.seq + 1),
                )
            self.handle(event)
        return "applied"

    def _attempt(self, topic: str, event: Event) -> bool:
        """Apply one event. False means stop here and try this lane again later."""
        try:
            self.counts[self._apply(topic, event)] += 1
        except Transient:
            return False
        except Exception as exc:  # any other error could be a poisoned message
            tries = self.db.execute(
                "INSERT INTO attempts VALUES (?, ?, ?, 1) ON CONFLICT DO UPDATE"
                " SET count = count + 1 RETURNING count",
                (topic, event.key, event.seq),
            ).fetchone()[0]
            if tries < MAX_ATTEMPTS:
                return False
            self._bury(topic, event.key, event.model_dump_json(), exc)
        return True

    def _bury(self, topic: str, key: str, body: str, error: Exception) -> None:
        letter = {"topic": topic, "event": body, "error": type(error).__name__}
        self.broker.publish(DEAD, key, json.dumps(letter))
        self.counts["dead"] += 1

    def _drain(self, topic: str, key: str) -> bool:
        """The gap may be closed now. Apply parked events for this key while they fit."""
        find = (
            "SELECT p.body, p.seq FROM parked p JOIN expected e USING (topic, key)"
            " WHERE p.topic = ? AND p.key = ? AND p.seq <= e.next ORDER BY p.seq LIMIT 1"
        )
        while row := self.db.execute(find, (topic, key)).fetchone():
            if not self._attempt(topic, Event.model_validate_json(row["body"])):
                return False
            self.db.execute(
                "DELETE FROM parked WHERE topic = ? AND key = ? AND seq = ?",
                (topic, key, row["seq"]),
            )
        return True

    def _process(self, record: Record) -> bool:
        try:
            event = Event.model_validate_json(record.body)
        except ValueError as exc:
            self._bury(record.topic, record.key, record.body, exc)
            return True
        return self._attempt(record.topic, event) and self._drain(record.topic, event.key)

    def step(self) -> int:
        """One pass over every partition. Returns how many records were acknowledged."""
        done = 0
        for topic in self.topics:
            for lane in range(self.broker.partitions):
                for record in self.broker.poll(self.name, topic, lane):
                    if not self._process(record):
                        break  # keep the order: later records in this lane wait
                    self.crash(f"{self.name}:before_ack")
                    self.broker.commit(self.name, record)
                    done += 1
        return done
