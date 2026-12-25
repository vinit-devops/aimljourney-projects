"""Signed keyset cursors.

A cursor names the last row the caller saw. It is signed so nobody can edit it, and bound to the
tenant and filter so it can't be replayed against a different list. It isn't encrypted.
"""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass


class BadCursor(ValueError):
    pass


@dataclass(frozen=True)
class Position:
    created_ms: int
    id: str


def _sign(secret: bytes, body: bytes) -> bytes:
    return hmac.new(secret, b"cursor-v1:" + body, hashlib.sha256).digest()


def seal(secret: bytes, tenant: str, state: str | None, position: Position) -> str:
    body = json.dumps([tenant, state, position.created_ms, position.id]).encode()
    return base64.urlsafe_b64encode(_sign(secret, body) + body).decode().rstrip("=")


def unseal(secret: bytes, tenant: str, state: str | None, cursor: str) -> Position:
    try:
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
    except ValueError as exc:
        raise BadCursor("cursor is not valid") from exc
    signature, body = raw[:32], raw[32:]
    if not hmac.compare_digest(signature, _sign(secret, body)):
        raise BadCursor("cursor is not valid")
    owner, wanted, created_ms, job_id = json.loads(body)
    if owner != tenant or wanted != state:
        raise BadCursor("cursor belongs to a different list")
    return Position(created_ms, job_id)
