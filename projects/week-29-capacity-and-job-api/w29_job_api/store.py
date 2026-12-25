"""Jobs in SQLite: idempotent submit, bounded queue, leases with fencing, keyset pages."""

import hashlib
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .contracts import Job, JobRequest, Lease, State
from .cursor import Position

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, idem_key TEXT NOT NULL, request_hash TEXT NOT NULL,
  kind TEXT NOT NULL, document TEXT NOT NULL, state TEXT NOT NULL, created_ms INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, lease_until_ms INTEGER, result TEXT,
  UNIQUE (tenant, idem_key));
CREATE INDEX IF NOT EXISTS jobs_page ON jobs (tenant, created_ms, id);
CREATE INDEX IF NOT EXISTS jobs_work ON jobs (state, created_ms, id);
"""
COLUMNS = "id, kind, document, state, created_ms, attempts, result"


class KeyReused(Exception):
    """The same idempotency key arrived with a different request."""


class LostLease(Exception):
    """Someone else holds a newer lease, or the job is already finished."""


@dataclass  # not frozen: Python attaches the traceback to an exception as it travels
class QueueFull(Exception):
    scope: str  # "tenant" or "service"
    depth: int


@dataclass(frozen=True)
class Limits:
    queue: int = 120
    tenant_queue: int = 60
    lease_ms: int = 30_000
    max_attempts: int = 3


def _job(row: sqlite3.Row) -> Job:
    return Job(**{name: row[name] for name in COLUMNS.split(", ")})


class JobStore:
    """`clock` returns milliseconds and is injected, so tests and the simulator own time."""

    def __init__(
        self,
        path: Path | str,
        clock: Callable[[], int],
        limits: Limits | None = None,
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self.clock, self.limits, self.new_id = clock, limits or Limits(), new_id
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def _write(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")  # take the write lock before reading the counts
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def depth(self, tenant: str | None = None) -> int:
        sql, args = "SELECT count(*) FROM jobs WHERE state = 'queued'", ()
        if tenant is not None:
            sql, args = sql + " AND tenant = ?", (tenant,)
        return self.db.execute(sql, args).fetchone()[0]

    def submit(self, tenant: str, key: str, request: JobRequest) -> tuple[Job, bool]:
        """Return the job and whether it is new. Raises QueueFull or KeyReused."""
        digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
        with self._write():
            row = self.db.execute(
                f"SELECT {COLUMNS}, request_hash FROM jobs WHERE tenant = ? AND idem_key = ?",  # noqa: S608
                (tenant, key),
            ).fetchone()
            if row is not None:
                # Checked before the limits: a retry of accepted work adds no load, so a full
                # queue must not turn it into an error.
                if row["request_hash"] != digest:
                    raise KeyReused(key)
                return _job(row), False
            if (mine := self.depth(tenant)) >= self.limits.tenant_queue:
                raise QueueFull("tenant", mine)
            if (everyone := self.depth()) >= self.limits.queue:
                raise QueueFull("service", everyone)
            job_id = self.new_id()
            self.db.execute(
                "INSERT INTO jobs (id, tenant, idem_key, request_hash, kind, document, state,"
                " created_ms) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
                (job_id, tenant, key, digest, request.kind, request.document, self.clock()),
            )
        job = self.get(tenant, job_id)
        assert job is not None
        return job, True

    def get(self, tenant: str, job_id: str) -> Job | None:
        row = self.db.execute(
            f"SELECT {COLUMNS} FROM jobs WHERE id = ? AND tenant = ?",  # noqa: S608
            (job_id, tenant),
        ).fetchone()
        return _job(row) if row else None

    def page(
        self, tenant: str, limit: int, after: Position | None = None, state: str | None = None
    ) -> list[Job]:
        """Newest first. (created_ms, id) is unique, so equal timestamps can't hide a row."""
        where, args = "tenant = ?", [tenant]
        if state:
            where, args = where + " AND state = ?", [*args, state]
        if after:
            where += " AND (created_ms, id) < (?, ?)"
            args = [*args, after.created_ms, after.id]
        rows = self.db.execute(
            f"SELECT {COLUMNS} FROM jobs WHERE {where}"  # noqa: S608
            " ORDER BY created_ms DESC, id DESC LIMIT ?",
            [*args, limit],
        )
        return [_job(row) for row in rows]

    def offset_page(self, tenant: str, limit: int, offset: int) -> list[Job]:
        """The version most people write first. Kept only to compare with `page`."""
        rows = self.db.execute(
            f"SELECT {COLUMNS} FROM jobs WHERE tenant = ?"  # noqa: S608
            " ORDER BY created_ms DESC, id DESC LIMIT ? OFFSET ?",
            (tenant, limit, offset),
        )
        return [_job(row) for row in rows]

    def lease(self) -> Lease | None:
        """Lend the oldest available job. `attempts` doubles as the fencing token."""
        now = self.clock()
        with self._write():
            # A job that keeps killing its worker must stop somewhere.
            self.db.execute(
                "UPDATE jobs SET state = 'failed', result = 'gave up after repeated lost leases'"
                " WHERE state = 'running' AND lease_until_ms <= ? AND attempts >= ?",
                (now, self.limits.max_attempts),
            )
            self.db.execute(
                "UPDATE jobs SET state = 'queued' WHERE state = 'running' AND lease_until_ms <= ?",
                (now,),
            )
            row = self.db.execute(
                "UPDATE jobs SET state = 'running', attempts = attempts + 1, lease_until_ms = ?"  # noqa: S608
                " WHERE id = (SELECT id FROM jobs WHERE state = 'queued'"
                f" ORDER BY created_ms, id LIMIT 1) RETURNING {COLUMNS}, lease_until_ms",
                (now + self.limits.lease_ms,),
            ).fetchone()
        if row is None:
            return None
        return Lease(job=_job(row), fence=row["attempts"], expires_ms=row["lease_until_ms"])

    def heartbeat(self, job_id: str, fence: int) -> int:
        """Extend a live lease. An expired one can't be revived: the job may be lent again."""
        now = self.clock()
        until = now + self.limits.lease_ms
        done = self.db.execute(
            "UPDATE jobs SET lease_until_ms = ? WHERE id = ? AND attempts = ?"
            " AND state = 'running' AND lease_until_ms > ?",
            (until, job_id, fence, now),
        )
        if done.rowcount != 1:
            raise LostLease(job_id)
        return until

    def finish(self, job_id: str, fence: int, ok: bool, result: str) -> None:
        """Only the newest lease holder may write, so a frozen worker can't overwrite its heir."""
        state = State.SUCCEEDED if ok else State.FAILED
        done = self.db.execute(
            "UPDATE jobs SET state = ?, result = ? WHERE id = ? AND attempts = ?"
            " AND state = 'running'",
            (state, result, job_id, fence),
        )
        if done.rowcount != 1:
            raise LostLease(job_id)
