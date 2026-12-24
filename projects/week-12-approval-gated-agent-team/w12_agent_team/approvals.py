"""Human approvals bound to one exact action, with an expiry and a single use.

There is deliberately no MCP tool for any of this. If agents could call it, they could approve
their own work.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from typing import NamedTuple

from .contracts import Action

SCHEMA = """
CREATE TABLE approvals (
  id           INTEGER PRIMARY KEY,
  action_hash  TEXT NOT NULL,
  requested_by TEXT NOT NULL,
  approver     TEXT,
  status       TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'declined', 'used')),
  expires_at   INTEGER NOT NULL
)
"""


class ApprovalRefused(ValueError):
    """The action may not run. The message says which rule stopped it."""


class ApprovalRequest(NamedTuple):
    approval_id: str
    action: Action


def action_hash(action: Action) -> str:
    """Hash the tool name and arguments in one canonical form, so key order cannot matter."""
    canonical = json.dumps(action.model_dump(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class ApprovalDesk:
    def __init__(self, db: sqlite3.Connection, clock: Callable[[], int], ttl: int = 1800) -> None:
        self._db, self._clock, self._ttl = db, clock, ttl
        db.execute(SCHEMA)

    def request(self, action: Action, requested_by: str) -> ApprovalRequest:
        with self._db:
            row = self._db.execute(
                "INSERT INTO approvals (action_hash, requested_by, status, expires_at)"
                " VALUES (?, ?, 'pending', ?)",
                (action_hash(action), requested_by, self._clock() + self._ttl),
            )
        return ApprovalRequest(f"A-{row.lastrowid}", action)

    def decide(self, approval_id: str, approver: str, approve: bool) -> None:
        with self._db:
            changed = self._db.execute(
                "UPDATE approvals SET status = ?, approver = ? "
                "WHERE id = ? AND status = 'pending' AND requested_by <> ?",
                ("approved" if approve else "declined", approver, _number(approval_id), approver),
            ).rowcount
        if not changed:
            raise ApprovalRefused("only a different person can decide a pending request, once")

    def consume(self, approval_id: str | None, action: Action) -> None:
        """Spend an approval. Call inside the transaction that performs the action."""
        if approval_id is None:
            raise ApprovalRefused("approval required")
        row = self._db.execute(
            "SELECT action_hash, status, expires_at FROM approvals WHERE id = ?",
            (_number(approval_id),),
        ).fetchone()
        if row is None:
            raise ApprovalRefused("unknown approval")
        if row[0] != action_hash(action):
            raise ApprovalRefused("approval is for a different action")
        if row[1] != "approved":
            raise ApprovalRefused(f"approval is {row[1]}")
        if self._clock() >= row[2]:
            raise ApprovalRefused("approval expired")
        # The status condition makes this safe even if another connection read the same row.
        changed = self._db.execute(
            "UPDATE approvals SET status = 'used' WHERE id = ? AND status = 'approved'",
            (_number(approval_id),),
        ).rowcount
        if changed != 1:
            raise ApprovalRefused("approval was used by another call")


def _number(approval_id: str) -> int:
    digits = approval_id.removeprefix("A-")
    return int(digits) if digits.isascii() and digits.isdigit() and len(digits) < 12 else -1
