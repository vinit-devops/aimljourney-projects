"""Signed access tokens in JWT form (HS256), small enough to read in one sitting.

Production systems should use a maintained library and an authorization server that signs with a
private key, so that a tool server can verify tokens without being able to create them.
"""

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Iterable

from pydantic import BaseModel, ValidationError

ISSUER = "https://login.example.com"


class InvalidToken(ValueError):
    """The bearer token must not be trusted. The message is safe to return to the caller."""


class Claims(BaseModel):
    iss: str
    sub: str
    aud: str
    exp: int
    scope: str

    @property
    def scopes(self) -> frozenset[str]:
        return frozenset(self.scope.split())


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def _sign(key: bytes, signed_part: str) -> bytes:
    return hmac.new(key, signed_part.encode(), hashlib.sha256).digest()


def issue(
    key: bytes, subject: str, audience: str, scopes: Iterable[str], now: int, ttl: int = 3600
) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    claims = Claims(
        iss=ISSUER, sub=subject, aud=audience, exp=now + ttl, scope=" ".join(sorted(scopes))
    )
    signed = ".".join(_encode(json.dumps(p).encode()) for p in (header, claims.model_dump()))
    return f"{signed}.{_encode(_sign(key, signed))}"


def verify(key: bytes, token: str, audience: str, now: int) -> Claims:
    signed, _, signature = token.rpartition(".")
    try:
        # Compare the signature first. Nothing inside the token means anything before that.
        # Compare text, not decoded bytes: Base64 can spell the same bytes in several ways.
        if not hmac.compare_digest(_encode(_sign(key, signed)).encode(), signature.encode()):
            raise InvalidToken("bad signature")
        header, payload = (json.loads(_decode(part)) for part in signed.split("."))
        claims = Claims.model_validate(payload)
    except (binascii.Error, UnicodeError, json.JSONDecodeError, ValidationError) as exc:
        raise InvalidToken("malformed token") from exc
    if header.get("alg") != "HS256" or claims.iss != ISSUER:
        raise InvalidToken("unexpected algorithm or issuer")
    if claims.aud != audience:
        raise InvalidToken("token was issued for another service")
    if now >= claims.exp:
        raise InvalidToken("token expired")
    return claims
