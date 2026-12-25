"""SQLite storage for runs, refunds and an audit trail whose events are chained by hash."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from .contracts import ActionRun, Actor, AuditEvent, Refund
from .ports import Order, StoredRun

_SCHEMA = """
CREATE TABLE orders (id TEXT PRIMARY KEY, tenant TEXT NOT NULL, paid_cents INTEGER NOT NULL);
CREATE TABLE runs (
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, requested_by TEXT NOT NULL,
  request_id TEXT NOT NULL, body TEXT NOT NULL
);
CREATE TABLE keys (
  tenant TEXT, key TEXT, fingerprint TEXT NOT NULL, run_id TEXT NOT NULL,
  PRIMARY KEY (tenant, key)
);
-- One refund per run, enforced by the database and not only by our code.
CREATE TABLE refunds (run_id TEXT PRIMARY KEY, order_id TEXT, amount_cents INTEGER NOT NULL);
CREATE TABLE audit (sequence INTEGER PRIMARY KEY, tenant TEXT NOT NULL, body TEXT NOT NULL);
"""


def event_hash(event: AuditEvent) -> str:
    body = event.model_dump(exclude={"hash"})
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class SqliteStore:
    def __init__(self, orders: Sequence[Order], path: str = ":memory:") -> None:
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.executescript(_SCHEMA)
        rows = [(o.id, o.tenant, o.paid_cents) for o in orders]
        self._db.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """No `await` may happen inside: the state change and its audit event land together."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def order(self, order_id: str) -> Order | None:
        row = self._db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return Order(row[0], row[1], row[2]) if row else None

    def save_run(self, stored: StoredRun) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?)",
            (
                stored.run.run_id,
                stored.tenant,
                stored.requested_by,
                stored.request_id,
                stored.run.model_dump_json(),
            ),
        )

    def run(self, tenant: str, run_id: str) -> StoredRun | None:
        row = self._db.execute(
            "SELECT tenant, requested_by, request_id, body FROM runs WHERE tenant = ? AND id = ?",
            (tenant, run_id),
        ).fetchone()
        if row is None:
            return None
        return StoredRun(row[0], row[1], row[2], ActionRun.model_validate_json(row[3]))

    def remember_key(self, tenant: str, key: str, fingerprint: str, run_id: str) -> None:
        self._db.execute("INSERT INTO keys VALUES (?, ?, ?, ?)", (tenant, key, fingerprint, run_id))

    def find_key(self, tenant: str, key: str) -> tuple[str, str] | None:
        return self._db.execute(
            "SELECT fingerprint, run_id FROM keys WHERE tenant = ? AND key = ?", (tenant, key)
        ).fetchone()

    def pay_refund(self, run_id: str, refund: Refund) -> str:
        row = (run_id, refund.order_id, refund.amount_cents)
        self._db.execute("INSERT INTO refunds VALUES (?, ?, ?)", row)
        return f"refund-{run_id}"

    def refunds(self) -> list[tuple[str, int]]:
        return self._db.execute("SELECT order_id, amount_cents FROM refunds").fetchall()

    def record(
        self,
        tenant: str,
        run_id: str,
        request_id: str,
        actors: Sequence[Actor],
        action: str,
        resource: str,
        outcome: str,
    ) -> None:
        last = self._db.execute("SELECT body FROM audit ORDER BY sequence DESC LIMIT 1").fetchone()
        before = AuditEvent.model_validate_json(last[0]) if last else None
        event = AuditEvent(
            sequence=before.sequence + 1 if before else 1,
            run_id=run_id,
            request_id=request_id,
            actors=list(actors),
            action=action,
            resource=resource,
            outcome=outcome,
            previous_hash=before.hash if before else "start",
            hash="",
        )
        event = event.model_copy(update={"hash": event_hash(event)})
        row = (event.sequence, tenant, event.model_dump_json())
        self._db.execute("INSERT INTO audit VALUES (?, ?, ?)", row)

    def events(self, tenant: str, run_id: str) -> list[AuditEvent]:
        rows = self._db.execute(
            "SELECT body FROM audit WHERE tenant = ? ORDER BY sequence", (tenant,)
        )
        events = [AuditEvent.model_validate_json(body) for (body,) in rows]
        return [e for e in events if e.run_id == run_id]

    def broken_audit_link(self) -> int | None:
        """Return the first event that was changed or removed. Truncating the end is not visible."""
        previous, expected = "start", 1
        for sequence, body in self._db.execute(
            "SELECT sequence, body FROM audit ORDER BY sequence"
        ):
            event = AuditEvent.model_validate_json(body)
            intact = event.hash == event_hash(event) and event.previous_hash == previous
            if not intact or sequence != expected:
                return expected
            previous, expected = event.hash, expected + 1
        return None
