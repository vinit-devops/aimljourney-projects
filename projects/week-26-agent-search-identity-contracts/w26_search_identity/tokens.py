"""Sign and check JSON Web Tokens with the claims Microsoft Entra ID puts in access tokens.

Test tokens here use HS256: one shared secret signs and checks. Entra signs with RS256, where a
private key signs and anybody can check with public keys from the tenant's JWKS address. The
claim checks are the same. In production use a maintained library for the signature.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass

SKEW = 300  # seconds of clock difference to forgive
Claims = Mapping[str, object]


class Rejected(Exception):
    """The token or the caller may not do this. The message is for logs, not for the caller."""


@dataclass(frozen=True)
class Expected:
    """What this service accepts. Every field is a decision made here, never read from the token."""

    issuer: str
    tenant: str
    audience: str
    secret: bytes


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(claims: Claims, secret: bytes) -> str:
    header = _encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    signed = f"{header}.{_encode(json.dumps(claims).encode())}"
    return f"{signed}.{_encode(hmac.digest(secret, signed.encode(), hashlib.sha256))}"


def validate(token: str, expected: Expected, now: float) -> dict[str, object]:
    """Return the claims, or raise Rejected. Nothing is believed until the signature is good."""
    try:
        head, body, signature = token.split(".")
        header = json.loads(_decode(head))
        given = signature.encode()
    except ValueError as exc:
        raise Rejected("malformed token") from exc
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise Rejected("algorithm not allowed")  # the token doesn't get to choose
    # Compare text, not decoded bytes: Base64 can spell the same bytes in several ways.
    real = hmac.digest(expected.secret, f"{head}.{body}".encode(), hashlib.sha256)
    if not hmac.compare_digest(given, _encode(real).encode()):
        raise Rejected("bad signature")
    claims: dict[str, object] = json.loads(_decode(body))
    if claims.get("iss") != expected.issuer or claims.get("tid") != expected.tenant:
        raise Rejected("wrong issuer or tenant")
    if claims.get("aud") != expected.audience:
        raise Rejected(f"wrong audience {claims.get('aud')}")
    starts, ends = claims.get("nbf"), claims.get("exp")
    if not isinstance(starts, int | float) or not isinstance(ends, int | float):
        raise Rejected("missing validity period")
    if now >= ends + SKEW:
        raise Rejected("expired")
    if now < starts - SKEW:
        raise Rejected("not valid yet")
    return claims


def app_only(claims: Claims) -> bool:
    """No `scp` claim means no signed-in user: a program is acting as itself."""
    return "scp" not in claims


def require_scope(claims: Claims, scope: str) -> None:
    """Delegated: a user is signed in and allowed this app to act for them."""
    if app_only(claims) or scope not in str(claims["scp"]).split():
        raise Rejected(f"needs delegated scope {scope}")


def require_role(claims: Claims, role: str) -> None:
    """An app role, assigned by an administrator to a user, a group or a program."""
    roles = claims.get("roles", [])
    if not isinstance(roles, list) or role not in roles:
        raise Rejected(f"needs app role {role}")


def user_groups(claims: Claims) -> list[str]:
    """Group ids of the user. Fails closed when Entra left them out of a large token."""
    if app_only(claims):
        raise Rejected("a program has no user groups")
    if "groups" not in claims and "_claim_names" in claims:
        raise Rejected("too many groups for the token, look them up in Microsoft Graph")
    groups = claims.get("groups", [])
    return [str(g) for g in groups] if isinstance(groups, list) else []
