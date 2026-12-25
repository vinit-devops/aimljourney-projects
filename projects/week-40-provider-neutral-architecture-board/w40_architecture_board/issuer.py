"""A local OpenID Connect issuer, small enough to read. For learning, never for real sign-in.

It covers the authorization code flow with PKCE. It signs with HS256 and the client's secret,
which OpenID Connect allows for clients that can keep one. Most real issuers use RS256 or ES256
and publish their public keys, which needs a crypto library that this course doesn't install.
"""

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

ISSUER = "https://login.example.com"
CLIENT_ID = "ai-portal"
REDIRECT = "https://portal.example.com/callback"
GROUPS = {"ana": ["support"], "vic": ["readers"], "olga": ["on-call"], "mallory": ["readers"]}


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def challenge(verifier: str) -> str:
    return b64(hashlib.sha256(verifier.encode()).digest())


def sign(claims: dict[str, Any], secret: str, alg: str = "HS256") -> str:
    head = b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    signed = f"{head}.{b64(json.dumps(claims).encode())}"
    mac = hmac.new(secret.encode(), signed.encode(), hashlib.sha256).digest()
    return f"{signed}.{b64(mac) if alg == 'HS256' else ''}"


class Issuer:
    """Holds one-time codes. `tamper` lets a probe play an attacker who swaps the token."""

    def __init__(self, clock: Callable[[], int]) -> None:
        self.clock = clock
        self.secret = secrets.token_urlsafe(32)
        self.codes: dict[str, dict[str, str]] = {}
        self.tamper: Callable[[dict[str, Any]], str] | None = None
        self.app = FastAPI()
        self.app.add_api_route("/authorize", self.authorize, methods=["GET"])
        self.app.add_api_route("/token", self.token, methods=["POST"], response_model=None)

    async def authorize(self, request: Request) -> RedirectResponse:
        q = dict(request.query_params)
        # Checked before any redirect: an open redirect would hand the code to a stranger.
        if q.get("client_id") != CLIENT_ID or q.get("redirect_uri") != REDIRECT:
            raise HTTPException(400, "unknown client or redirect address")
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            raise HTTPException(400, "PKCE with S256 is required")
        if q.get("user") not in GROUPS:  # Stands in for a password and a second factor.
            raise HTTPException(401, "not signed in")
        code = secrets.token_urlsafe(24)
        self.codes[code] = q | {"expires": str(self.clock() + 60)}
        return RedirectResponse(f"{REDIRECT}?{urlencode({'code': code, 'state': q['state']})}", 302)

    async def token(self, request: Request) -> dict[str, str]:
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        if form.get("client_id") != CLIENT_ID or not hmac.compare_digest(
            form.get("client_secret", ""), self.secret
        ):
            raise HTTPException(401, "unknown client")
        grant = self.codes.pop(form.get("code", ""), None)  # Gone after one try, right or wrong.
        if (
            grant is None
            or self.clock() > int(grant["expires"])
            or form.get("redirect_uri") != grant["redirect_uri"]
            or challenge(form.get("code_verifier", "")) != grant["code_challenge"]
        ):
            raise HTTPException(400, "invalid_grant")
        claims = {
            "iss": ISSUER, "aud": CLIENT_ID, "sub": grant["user"], "nonce": grant["nonce"],
            "iat": self.clock(), "exp": self.clock() + 300, "groups": GROUPS[grant["user"]],
        }  # fmt: skip
        token = self.tamper(claims) if self.tamper else sign(claims, self.secret)
        return {"id_token": token, "token_type": "Bearer"}
