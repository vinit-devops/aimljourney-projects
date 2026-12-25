"""The AI portal every option shares: OpenID Connect sign-in, roles, tool limits and a stop."""

import hmac
import json
import secrets
from collections.abc import Callable, Collection
from hashlib import sha256
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from .issuer import CLIENT_ID, ISSUER, REDIRECT, b64, challenge, unb64

# What each group may do. Money tools carry a limit in cents.
TOOLS: dict[str, dict[str, int | None]] = {
    "readers": {"search": None},
    "support": {"search": None, "refund": 5_000},
    "on-call": {"search": None, "stop": None},
}


class Call(BaseModel):
    cents: int = 0


class Portal:
    def __init__(
        self, clock: Callable[[], int], secret: str, issuer: httpx.AsyncBaseTransport,
        skips: Collection[str] = (),
    ) -> None:  # fmt: skip
        self.clock, self.secret, self.issuer, self.skips = clock, secret, issuer, set(skips)
        self.pending: dict[str, dict[str, str]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.stopped = False
        self.app = FastAPI()
        self.app.add_api_route("/login", self.login, methods=["GET"])
        self.app.add_api_route("/callback", self.callback, methods=["GET"])
        self.app.add_api_route("/me", self.me, methods=["GET"])
        self.app.add_api_route("/tools/{name}", self.tool, methods=["POST"])

    async def login(self) -> Response:
        """Start a sign-in. The secrets stay here, and the browser gets only a cookie."""
        attempt, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
        state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
        self.pending[attempt] = {"state": state, "nonce": nonce, "verifier": verifier}
        query = {
            "response_type": "code", "scope": "openid", "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT, "state": state, "nonce": nonce,
            "code_challenge": challenge(verifier), "code_challenge_method": "S256",
        }  # fmt: skip
        reply = RedirectResponse(f"{ISSUER}/authorize?{urlencode(query)}", 302)
        reply.set_cookie("attempt", attempt, httponly=True, secure=True, samesite="lax")
        return reply

    async def callback(self, request: Request, code: str, state: str) -> Response:
        attempt = self.pending.pop(request.cookies.get("attempt", ""), None)
        if attempt is None:
            raise HTTPException(400, "no sign-in was started in this browser")
        if "state" not in self.skips and not hmac.compare_digest(state, attempt["state"]):
            raise HTTPException(400, "state belongs to another browser")
        form = {
            "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
            "client_id": CLIENT_ID, "client_secret": self.secret,
            "code_verifier": attempt["verifier"],
        }  # fmt: skip
        async with httpx.AsyncClient(transport=self.issuer) as client:
            answer = await client.post(f"{ISSUER}/token", data=form)
        if answer.status_code != 200:
            raise HTTPException(400, "the issuer refused the code")
        claims = self.check(answer.json()["id_token"], attempt["nonce"])
        session = secrets.token_urlsafe(24)
        self.sessions[session] = {"user": claims["sub"], "groups": claims["groups"]}
        reply = JSONResponse({"user": claims["sub"]})
        reply.set_cookie("session", session, httponly=True, secure=True, samesite="lax")
        return reply

    def check(self, token: str, nonce: str) -> dict[str, Any]:
        """Validate an ID token. The signature comes first, since the rest is only text before."""
        try:
            head, body, signature = token.split(".")
            algorithm = json.loads(unb64(head))["alg"]
            mac = hmac.new(self.secret.encode(), f"{head}.{body}".encode(), sha256).digest()
            # Compare text, not decoded bytes: Base64 can spell the same bytes in several ways.
            genuine = hmac.compare_digest(b64(mac).encode(), signature.encode())
            genuine = genuine and algorithm == "HS256"
            claims = json.loads(unb64(body))
        except (ValueError, KeyError) as exc:
            raise HTTPException(400, "not a token") from exc
        checks = {
            "signature": genuine,
            "issuer": claims.get("iss") == ISSUER,
            "audience": claims.get("aud") == CLIENT_ID,
            "expiry": self.clock() < claims.get("exp", 0),
            "nonce": claims.get("nonce") == nonce,
        }
        failed = [name for name, passed in checks.items() if not passed and name not in self.skips]
        if failed:
            raise HTTPException(400, f"token refused: {', '.join(failed)}")
        return claims

    def person(self, request: Request) -> dict[str, Any]:
        session = self.sessions.get(request.cookies.get("session", ""))
        if session is None:
            raise HTTPException(401, "sign in first")
        return session

    async def me(self, request: Request) -> dict[str, Any]:
        return self.person(request)

    async def tool(self, request: Request, name: str, call: Call) -> dict[str, str]:
        person = self.person(request)
        grants = [TOOLS[g] for g in person["groups"] if name in TOOLS.get(g, {})]
        if not grants:
            raise HTTPException(403, "your group can't use this tool")
        limit = grants[0][name]
        if limit is not None and not 0 < call.cents <= limit:
            raise HTTPException(403, "over the limit, ask a person")
        if name == "stop":
            self.stopped = True
        elif self.stopped:
            raise HTTPException(503, "stopped by the person on call")
        return {"status": "done"}
