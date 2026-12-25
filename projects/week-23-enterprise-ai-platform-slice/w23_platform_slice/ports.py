"""What the runtime needs from the other modules. Modules meet here and nowhere else."""

import re
from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from .contracts import ActionRun, Actor, AuditEvent, Refund


def sentences(text: str) -> list[str]:
    """Shared by the model that quotes and the runtime that checks the quote."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class PlatformError(Exception):
    """A failure with a stable code. The HTTP layer decides which status it becomes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class User:
    id: str
    tenant: str
    roles: frozenset[str]


@dataclass(frozen=True)
class Passage:
    document_id: str
    version: int
    text: str


@dataclass(frozen=True)
class Draft:
    """An answer the model suggests. `source` is the passage it claims to use."""

    text: str
    source: str | None


@dataclass(frozen=True)
class Order:
    id: str
    tenant: str
    paid_cents: int


@dataclass(frozen=True)
class Ruling:
    effect: Literal["allow", "needs_approval", "deny"]
    reason: str


@dataclass(frozen=True)
class StoredRun:
    tenant: str
    requested_by: str
    request_id: str
    run: ActionRun


class Retrieval(Protocol):
    def search(self, tenant: str, question: str, limit: int) -> list[Passage]: ...


class Gateway(Protocol):
    async def draft(self, tenant: str, question: str, passages: Sequence[Passage]) -> Draft: ...
    async def propose(self, tenant: str, instruction: str) -> Refund | None: ...


class Policy(Protocol):
    def can(self, user: User, permission: str) -> Ruling: ...
    def refund(self, user: User, order: Order | None, refund: Refund) -> Ruling: ...
    def approval(self, approver: User, stored: StoredRun) -> Ruling: ...


class Store(Protocol):
    """Runs, effects and audit events share one database so they can share a transaction."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def order(self, order_id: str) -> Order | None: ...
    def save_run(self, stored: StoredRun) -> None: ...
    def run(self, tenant: str, run_id: str) -> StoredRun | None: ...
    def remember_key(self, tenant: str, key: str, fingerprint: str, run_id: str) -> None: ...
    def find_key(self, tenant: str, key: str) -> tuple[str, str] | None: ...
    def pay_refund(self, run_id: str, refund: Refund) -> str: ...
    def record(
        self,
        tenant: str,
        run_id: str,
        request_id: str,
        actors: Sequence[Actor],
        action: str,
        resource: str,
        outcome: str,
    ) -> None: ...
    def events(self, tenant: str, run_id: str) -> list[AuditEvent]: ...
