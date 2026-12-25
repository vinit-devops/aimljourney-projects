"""Signed tokens in JWT form, with one fixed algorithm and rotating keys.

HMAC keeps this runnable with the standard library, and has a cost worth knowing: whoever can
check a token can also make one. Real services share a public key and keep the private one, for
example with ES256 and a published key set. Use a maintained library for that.
"""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass, field
from typing import Any

ISSUER = "https://control.example.com"
Claims = dict[str, Any]


class Denied(Exception):
    """Refused, with a reason for the log. Callers decide how much of it to show."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class Secret:
    """A string that doesn't print itself. `reveal` makes each real use easy to search for."""

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret(****)"

    __str__ = __repr__


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def fingerprint(action: str, arguments: dict[str, Any]) -> str:
    """Ties a pass to one exact request. Sorted keys, so equal arguments always match."""
    text = json.dumps([action, arguments], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class KeyRing:
    """One key signs. Older ones still verify until every token they signed has expired."""

    active: str = ""
    keys: dict[str, bytes] = field(default_factory=dict)
    retired_at: dict[str, float] = field(default_factory=dict)

    def rotate(self, now: float, overlap: float) -> str:
        if self.active:
            self.retired_at[self.active] = now + overlap
        self.active = f"key-{len(self.keys) + 1}"
        self.keys[self.active] = secrets.token_bytes(32)
        return self.active

    def revoke(self, kid: str) -> None:
        """For a leaked key: no overlap, although valid tokens stop working too."""
        self.retired_at[kid] = float("-inf")

    def sign(self, claims: Claims) -> str:
        head = _encode(json.dumps({"alg": "HS256", "typ": "JWT", "kid": self.active}).encode())
        body = f"{head}.{_encode(json.dumps(claims).encode())}"
        mac = hmac.new(self.keys[self.active], body.encode(), hashlib.sha256).digest()
        return f"{body}.{_encode(mac)}"

    def verify(self, token: str, audience: str, now: float) -> Claims:
        try:
            head, payload, signature = token.split(".")
            header, given = json.loads(_decode(head)), signature.encode()
            # The header picks a key by name, never the algorithm. Letting the token choose how
            # it is checked is how "alg: none" attacks work.
            key = self.keys[header["kid"]]
            wrong_algorithm = header["alg"] != "HS256"
        except (ValueError, KeyError, TypeError) as exc:
            raise Denied("invalid_token", "malformed or unknown key") from exc
        expected = hmac.new(key, f"{head}.{payload}".encode(), hashlib.sha256).digest()
        # Compare text, not decoded bytes: Base64 can spell the same bytes in several ways.
        if wrong_algorithm or not hmac.compare_digest(given, _encode(expected).encode()):
            raise Denied("invalid_token", "bad signature")
        if now >= self.retired_at.get(header["kid"], float("inf")):
            raise Denied("invalid_token", "retired key")
        claims = json.loads(_decode(payload))
        check_time(claims, now)
        check_audience(claims, audience)
        return claims


def check_time(claims: Claims, now: float) -> None:
    if now >= claims["exp"]:
        raise Denied("invalid_token", "expired")


def check_audience(claims: Claims, audience: str) -> None:
    if claims["iss"] != ISSUER or claims["aud"] != audience:
        raise Denied("invalid_token", "issued for another service")
