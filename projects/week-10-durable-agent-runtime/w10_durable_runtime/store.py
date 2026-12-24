"""Everything the runtime must not forget, in one SQLite file.

The rule that makes the rest work: a step's new state, its position and the messages it wants
sent are saved in one transaction. A crash leaves all of them or none of them.
"""

import json
import sqlite3
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, status TEXT NOT NULL, step TEXT NOT NULL, seq INTEGER NOT NULL,
  attempt INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL, worker TEXT, lease_until INTEGER,
  fence INTEGER NOT NULL DEFAULT 0, cancel INTEGER NOT NULL DEFAULT 0, error TEXT);
CREATE TABLE IF NOT EXISTS checkpoints (
  run_id TEXT, seq INTEGER, step TEXT, state TEXT NOT NULL, fence INTEGER,
  PRIMARY KEY (run_id, seq));
CREATE TABLE IF NOT EXISTS outbox (
  key TEXT PRIMARY KEY, run_id TEXT, kind TEXT, payload TEXT, status TEXT NOT NULL,
  due INTEGER NOT NULL, attempt INTEGER NOT NULL DEFAULT 0, response TEXT);
CREATE TABLE IF NOT EXISTS memory (
  subject TEXT, name TEXT, value TEXT, from_run TEXT, PRIMARY KEY (subject, name));
"""
LEASE, MAX_ATTEMPTS = 30, 4
FINAL = {"succeeded", "failed", "cancelled"}
ALLOWED = {
    "ready": {"running", "cancelled"},
    "running": {"running", "ready", *FINAL},  # running again means another worker took over
}


class LostLease(Exception):
    """Another worker owns this run now. Stop, and change nothing."""


@dataclass(frozen=True)
class Claim:
    run_id: str
    fence: int  # goes up on every claim, so an old claim can be recognised
    seq: int
    step: str
    state: dict[str, Any]


@dataclass(frozen=True)
class Effect:
    """Something to do outside the database, such as placing an order."""

    kind: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class StepResult:
    state: dict[str, Any]
    next: str
    effects: list[Effect] = field(default_factory=list)
    remember: dict[tuple[str, str], str] = field(default_factory=dict)


@dataclass(frozen=True)
class Outgoing:
    key: str
    kind: str
    payload: dict[str, Any]
    attempt: int


class Store:
    def __init__(
        self, path: Path, hook: Callable[[str], None] = lambda _: None, fenced: bool = True
    ) -> None:
        """`hook` lets tests stop the process at a named point. `fenced=False` removes the
        ownership check and exists only for the `stale` experiment."""
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.executescript(SCHEMA)
        self.hook, self.fenced = hook, fenced

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # Runs ----------------------------------------------------------------------------------

    def create(self, run_id: str, state: dict[str, Any], step: str, now: int = 0) -> bool:
        """Starting the same run twice is harmless, so a caller may retry a start request."""
        with self.transaction():
            made = self.db.execute(
                "INSERT OR IGNORE INTO runs (id, status, step, seq, due)"
                " VALUES (?, 'ready', ?, 0, ?)",
                (run_id, step, now),
            ).rowcount
            if made:
                self._checkpoint(run_id, 0, step, state, 0)
        return bool(made)

    def _checkpoint(self, run_id: str, seq: int, step: str, state: object, fence: int) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO checkpoints VALUES (?, ?, ?, ?, ?)",
            (run_id, seq, step, json.dumps(state, sort_keys=True), fence),
        )

    def claim(self, worker: str, now: int) -> Claim | None:
        """Take the oldest run that is due, or whose owner stopped renewing its lease."""
        with self.transaction():
            row = self.db.execute(
                """SELECT * FROM runs WHERE (status = 'ready' AND due <= ?)
                   OR (status = 'running' AND lease_until <= ?) ORDER BY due, id LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            if row["cancel"]:
                self._cancel(row["id"], row["status"], now)
                return None
            self._move(row["id"], row["status"], "running")
            self.db.execute(
                "UPDATE runs SET worker = ?, lease_until = ?, fence = fence + 1 WHERE id = ?",
                (worker, now + LEASE, row["id"]),
            )
            saved = self.checkpoint(row["id"], row["seq"])
        self.hook("claimed")
        return Claim(row["id"], row["fence"] + 1, row["seq"], saved[0], saved[1])

    def commit(self, claim: Claim, result: StepResult, now: int) -> Claim | None:
        """Save one finished step. Returns the claim for the next step, or None at the end."""
        with self.transaction():
            run = self._owned(claim)
            if run["cancel"]:
                self._cancel(claim.run_id, "running", now)  # this step's work is dropped
                return None
            seq = claim.seq + 1
            self._checkpoint(claim.run_id, seq, result.next, result.state, claim.fence)
            for number, effect in enumerate(result.effects):
                key = f"{claim.run_id}:{seq}:{number}"
                self._send_later(key, claim.run_id, effect, now)
            for (subject, name), value in result.remember.items():
                self.db.execute(
                    "INSERT OR REPLACE INTO memory VALUES (?, ?, ?, ?)",
                    (subject, name, value, claim.run_id),
                )
            self.hook("mid_commit")
            done = result.next == "end"
            self._move(claim.run_id, "running", "succeeded" if done else "running")
            self.db.execute(
                "UPDATE runs SET step = ?, seq = ?, attempt = 0, lease_until = ? WHERE id = ?",
                (result.next, seq, now + LEASE, claim.run_id),
            )
        self.hook("committed")
        return None if done else Claim(claim.run_id, claim.fence, seq, result.next, result.state)

    def release(
        self, claim: Claim, now: int, error: str | None = None, final: bool = False
    ) -> None:
        """Give the run back without progress: to wait, to retry later, or as failed."""
        with self.transaction():
            attempt = self._owned(claim)["attempt"] + (error is not None)
            failed = final or attempt >= MAX_ATTEMPTS
            self._move(claim.run_id, "running", "failed" if failed else "ready")
            # A waiting run is woken by `_wake` when its answer arrives. Looking again after one
            # lease is only a safety net. Looking again at once would keep a worker spinning.
            due = now + (backoff(attempt, claim.run_id) if error else LEASE)
            self.db.execute(
                "UPDATE runs SET attempt = ?, due = ?, error = ?, worker = NULL WHERE id = ?",
                (attempt, due, error, claim.run_id),
            )

    def _owned(self, claim: Claim) -> sqlite3.Row:
        run = self.run(claim.run_id)
        if self.fenced and (run["fence"] != claim.fence or run["status"] != "running"):
            raise LostLease(f"{claim.run_id}: fence {claim.fence} is old, now {run['fence']}")
        return run

    def _move(self, run_id: str, old: str, new: str) -> None:
        if self.fenced and new not in ALLOWED.get(old, set()):
            raise ValueError(f"a run can't go from {old} to {new}")
        self.db.execute("UPDATE runs SET status = ? WHERE id = ?", (new, run_id))

    def run(self, run_id: str) -> sqlite3.Row:
        return self.db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()

    def checkpoint(self, run_id: str, seq: int) -> tuple[str, dict[str, Any]]:
        row = self.db.execute(
            "SELECT step, state FROM checkpoints WHERE run_id = ? AND seq = ?", (run_id, seq)
        ).fetchone()
        if row is None:
            raise LookupError(f"{run_id} has no checkpoint {seq}")
        return row["step"], json.loads(row["state"])

    def history(self, run_id: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM checkpoints WHERE run_id = ? ORDER BY seq", (run_id,)
        ).fetchall()

    def fork(self, run_id: str, seq: int, new_id: str, changes: dict[str, Any], now: int) -> bool:
        """Start a new run from an old checkpoint. Its effects are new and will really happen."""
        step, state = self.checkpoint(run_id, seq)
        return self.create(new_id, {**state, **changes}, step, now)

    def prune(self, run_id: str) -> None:
        """Drop the history of a finished run. Memory written by the run stays."""
        if self.run(run_id)["status"] not in FINAL:
            raise ValueError("only a finished run can be pruned")
        self.db.execute("DELETE FROM checkpoints WHERE run_id = ?", (run_id,))

    def recall(self, subject: str, name: str) -> str | None:
        row = self.db.execute(
            "SELECT value FROM memory WHERE subject = ? AND name = ?", (subject, name)
        ).fetchone()
        return row["value"] if row else None

    # Cancelling ------------------------------------------------------------------------------

    def request_cancel(self, run_id: str) -> bool:
        """Ask a run to stop. The owner sees this at its next claim or commit."""
        changed = self.db.execute(
            "UPDATE runs SET cancel = 1 WHERE id = ? AND status IN ('ready', 'running')", (run_id,)
        ).rowcount
        return bool(changed)

    def _cancel(self, run_id: str, status: str, now: int) -> None:
        self._move(run_id, status, "cancelled")
        # Nobody has tried to send a pending row, so dropping it is safe. A row being sent may
        # already have worked, so it must finish. It is undone when its answer arrives.
        self.db.execute(
            "UPDATE outbox SET status = 'dropped' WHERE run_id = ? AND status = 'pending'",
            (run_id,),
        )
        for row in self.db.execute(
            "SELECT * FROM outbox WHERE run_id = ? AND status = 'delivered'", (run_id,)
        ).fetchall():
            self._undo(row["key"], run_id, row["kind"], json.loads(row["response"]), now)

    def _undo(self, key: str, run_id: str, kind: str, response: object, now: int) -> None:
        if kind == "place_order":
            self._send_later(f"{key}:undo", run_id, Effect("cancel_order", {"of": response}), now)

    # Outbox ------------------------------------------------------------------------------------

    def _send_later(self, key: str, run_id: str, effect: Effect, now: int) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO outbox (key, run_id, kind, payload, status, due)"
            " VALUES (?, ?, ?, ?, 'pending', ?)",
            (key, run_id, effect.kind, json.dumps(effect.payload, sort_keys=True), now),
        )

    def take_outgoing(self, now: int) -> Outgoing | None:
        """Mark one row as being sent before sending it, and reserve it for one lease."""
        with self.transaction():
            row = self.db.execute(
                """SELECT * FROM outbox WHERE status IN ('pending', 'sending') AND due <= ?
                   ORDER BY due, key LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                return None
            self.db.execute(
                "UPDATE outbox SET status = 'sending', due = ? WHERE key = ?",
                (now + LEASE, row["key"]),
            )
        self.hook("effect_taken")
        return Outgoing(row["key"], row["kind"], json.loads(row["payload"]), row["attempt"])

    def delivered(self, key: str, response: object, now: int) -> None:
        with self.transaction():
            row = self.db.execute("SELECT * FROM outbox WHERE key = ?", (key,)).fetchone()
            self.db.execute(
                "UPDATE outbox SET status = 'delivered', response = ? WHERE key = ?",
                (json.dumps(response), key),
            )
            self._wake(row["run_id"], now)
            if self.run(row["run_id"])["status"] == "cancelled":
                self._undo(key, row["run_id"], row["kind"], response, now)
        self.hook("effect_recorded")

    def send_failed(self, out: Outgoing, now: int, final: bool) -> None:
        attempt = out.attempt + 1
        dead = final or attempt >= MAX_ATTEMPTS
        due = now + backoff(attempt, out.key)
        with self.transaction():
            row = self.db.execute(
                "UPDATE outbox SET status = ?, attempt = ?, due = ? WHERE key = ? RETURNING run_id",
                ("dead" if dead else "sending", attempt, due, out.key),
            ).fetchone()
            if dead:
                self._wake(row["run_id"], now)

    def _wake(self, run_id: str, now: int) -> None:
        self.db.execute("UPDATE runs SET due = ? WHERE id = ? AND status = 'ready'", (now, run_id))

    def outgoing(self, run_id: str, kind: str) -> tuple[str, Any] | None:
        row = self.db.execute(
            "SELECT status, response FROM outbox WHERE run_id = ? AND kind = ? ORDER BY key",
            (run_id, kind),
        ).fetchone()
        return (row["status"], json.loads(row["response"] or "null")) if row else None

    def next_due(self) -> int | None:
        """When something will need doing. None means everything is finished."""
        return self.db.execute(
            """SELECT min(t) FROM (
                 SELECT due AS t FROM runs WHERE status = 'ready' UNION ALL
                 SELECT lease_until FROM runs WHERE status = 'running' UNION ALL
                 SELECT due FROM outbox WHERE status IN ('pending', 'sending'))"""
        ).fetchone()[0]


def backoff(attempt: int, key: str) -> int:
    """Wait 2, 4, 8 seconds and so on, plus a spread so that many runs don't retry together."""
    spread = zlib.crc32(f"{key}:{attempt}".encode()) % (2**attempt)
    return 2**attempt + spread
