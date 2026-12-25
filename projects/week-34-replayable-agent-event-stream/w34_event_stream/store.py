"""The durable log. SQLite holds events for clients and, separately, audit records for people."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .schema import CURRENT, TERMINAL, Event, Json, Payload, upcast

TABLES = """
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, status TEXT NOT NULL,
  steps_done INTEGER NOT NULL DEFAULT 0,
  last_seq INTEGER NOT NULL DEFAULT 0, trimmed_to INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS viewers(
  run_id TEXT NOT NULL REFERENCES runs(id), user TEXT NOT NULL, PRIMARY KEY(run_id, user));
CREATE TABLE IF NOT EXISTS events(
  run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, kind TEXT NOT NULL,
  version INTEGER NOT NULL, payload TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(run_id, seq));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  run_id TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
  BEGIN SELECT RAISE(ABORT, 'audit rows are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
  BEGIN SELECT RAISE(ABORT, 'audit rows are append-only'); END;
"""


@dataclass(frozen=True)
class Run:
    id: str
    owner: str
    status: str
    steps_done: int
    last_seq: int
    trimmed_to: int

    @property
    def finished(self) -> bool:
        return self.status in ("finished", "failed")

    def snapshot(self) -> Json:
        """The run's state after event `last_seq`. The number is part of the snapshot."""
        return {"status": self.status, "steps_done": self.steps_done, "last_seq": self.last_seq}


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str, clock: Callable[[], str] = utc_now) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(TABLES)
        self.clock = clock

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        # IMMEDIATE takes the write lock first, so two writers can't pick the same seq.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def create_run(self, run_id: str, owner: str) -> None:
        with self.transaction():
            self.db.execute(
                "INSERT INTO runs(id, owner, status) VALUES (?, ?, 'running')", (run_id, owner)
            )
            self._audit(owner, "run.create", run_id, "allowed", {})

    def append(self, run_id: str, kind: str, payload: Payload, audit: Json | None = None) -> Event:
        """Add one event. `audit` carries detail for auditors that clients must not see."""
        version, model = CURRENT[kind]
        if not isinstance(payload, model):
            raise TypeError(f"{kind} needs {model.__name__}")
        with self.transaction():
            run = self.run(run_id)
            if run.finished:
                raise ValueError(f"{run_id} already ended, no more events are allowed")
            event = Event(
                run_id, run.last_seq + 1, kind, version, payload.model_dump(), self.clock()
            )
            self._insert(event)
            if audit is not None:
                self._audit("agent", kind, run_id, "done", audit)
        return event

    def import_raw(self, run_id: str, kind: str, version: int, payload: Json) -> None:
        """Write a row as an older release would have written it."""
        with self.transaction():
            seq = self.run(run_id).last_seq + 1
            self._insert(Event(run_id, seq, kind, version, payload, self.clock()))

    def _insert(self, e: Event) -> None:
        self.db.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
            (e.run_id, e.seq, e.kind, e.version, json.dumps(e.payload), e.at),
        )
        status = e.kind.removeprefix("run.") if e.kind in TERMINAL else "running"
        self.db.execute(
            "UPDATE runs SET last_seq = ?, status = ?, steps_done = steps_done + ? WHERE id = ?",
            (e.seq, status, e.kind == "step.finished", e.run_id),
        )

    def events(self, run_id: str, after: int, limit: int = 100) -> list[Event]:
        rows = self.db.execute(
            "SELECT seq, kind, version, payload, at FROM events"
            " WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT ?",
            (run_id, after, limit),
        ).fetchall()
        result = []
        for seq, kind, version, payload, at in rows:
            version, current = upcast(kind, version, json.loads(payload))
            result.append(Event(run_id, seq, kind, version, current, at))
        return result

    def run(self, run_id: str) -> Run:
        row = self.db.execute(
            "SELECT id, owner, status, steps_done, last_seq, trimmed_to FROM runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise KeyError(run_id)
        return Run(*row)

    def trim(self, run_id: str, keep: int) -> None:
        """Drop old client events. Audit rows have their own, longer, life."""
        with self.transaction():
            cut = max(0, self.run(run_id).last_seq - keep)
            self.db.execute("DELETE FROM events WHERE run_id = ? AND seq <= ?", (run_id, cut))
            self.db.execute(
                "UPDATE runs SET trimmed_to = MAX(trimmed_to, ?) WHERE id = ?", (cut, run_id)
            )

    def may_read(self, run_id: str, user: str) -> bool:
        return bool(
            self.db.execute(
                "SELECT 1 FROM runs WHERE id = ? AND owner = ?"
                " UNION SELECT 1 FROM viewers WHERE run_id = ? AND user = ?",
                (run_id, user, run_id, user),
            ).fetchone()
        )

    def share(self, run_id: str, owner: str, viewer: str, *, allow: bool) -> None:
        with self.transaction():
            sql = "INSERT OR IGNORE INTO viewers VALUES (?, ?)"
            if not allow:
                sql = "DELETE FROM viewers WHERE run_id = ? AND user = ?"
            self.db.execute(sql, (run_id, viewer))
            action = "run.share" if allow else "run.unshare"
            self._audit(owner, action, run_id, "allowed", {"viewer": viewer})

    def audit(self, actor: str, action: str, run_id: str, outcome: str, detail: Json) -> None:
        with self.transaction():
            self._audit(actor, action, run_id, outcome, detail)

    def _audit(self, actor: str, action: str, run_id: str, outcome: str, detail: Json) -> None:
        self.db.execute(
            "INSERT INTO audit(at, actor, action, run_id, outcome, detail)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (self.clock(), actor, action, run_id, outcome, json.dumps(detail, sort_keys=True)),
        )

    def audit_rows(self, run_id: str) -> list[Json]:
        rows = self.db.execute(
            "SELECT at, actor, action, outcome, detail FROM audit WHERE run_id = ? ORDER BY id",
            (run_id,),
        ).fetchall()
        names = ("at", "actor", "action", "outcome")
        return [{**dict(zip(names, r[:4], strict=True)), "detail": json.loads(r[4])} for r in rows]

    def fail_interrupted(self) -> int:
        """After a restart no agent is working on 'running' runs, so end them for their readers."""
        rows = self.db.execute("SELECT id FROM runs WHERE status = 'running'").fetchall()
        reason = CURRENT["run.failed"][1].model_validate({"reason": "server restarted"})
        for (run_id,) in rows:
            self.append(run_id, "run.failed", reason, audit={"cause": "restart"})
        return len(rows)
