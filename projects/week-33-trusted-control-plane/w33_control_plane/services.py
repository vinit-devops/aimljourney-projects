"""Two services behind passes: an MCP-style tool server and the payments API it depends on.

The tool server speaks the `tools/call` part of MCP's JSON-RPC and nothing else of it.
"""

import re
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .exchange import ControlPlane
from .tokens import Claims, Denied, KeyRing, Secret, fingerprint

ORDERS = {
    "ORD-1": {"tenant": "acme", "item": "desk lamp", "cents": 4000},
    "ORD-2": {"tenant": "birch", "item": "oak table", "cents": 90000},
}
SCOPES = {"read_order": "orders:read", "refund_order": "refunds:write"}
PAYMENTS_URL = "https://payments.example.com"


def check_scope(claims: Claims, needed: str) -> None:
    if needed not in claims["scope"].split():
        raise Denied("insufficient_scope", needed)


def check_binding(claims: Claims, action: str, arguments: dict[str, Any]) -> None:
    if claims["bind"] != fingerprint(action, arguments):
        raise Denied("invalid_token", "this pass was issued for a different request")


def check_owner(claims: Claims, order: dict[str, Any] | None) -> dict[str, Any]:
    """The tenant comes from the pass. An argument is only what somebody typed."""
    if order is None or order["tenant"] != claims["tenant"]:
        raise Denied("not_found", "no such order")
    return order


class Gate:
    """What every service does before it does anything else."""

    def __init__(self, name: str, keys: KeyRing, clock: Callable[[], float]) -> None:
        self.name, self.keys, self.clock = name, keys, clock
        self.used: dict[str, float] = {}  # one process only. Several need a shared store

    def admit(self, request: Request, action: str, arguments: dict[str, Any], scope: str) -> Claims:
        header = request.headers.get("authorization", "")
        if not (match := re.fullmatch(r"Bearer ([\w.-]+)", header)):
            raise Denied("invalid_token", "missing pass")
        claims = self.keys.verify(match[1], self.name, self.clock())
        check_scope(claims, scope)
        check_binding(claims, action, arguments)
        if scope.endswith(":write"):
            self.spend(claims)
        return claims

    def spend(self, claims: Claims) -> None:
        """A pass that changes something works once. Entries go when the pass would expire."""
        now = self.clock()
        self.used = {jti: exp for jti, exp in self.used.items() if exp > now}
        if claims["jti"] in self.used:
            raise Denied("invalid_token", "already used")
        self.used[claims["jti"]] = claims["exp"]


def refuse(exc: Denied, name: str) -> JSONResponse:
    status = {"invalid_token": 401, "insufficient_scope": 403, "not_found": 404}.get(exc.code, 403)
    where = f"https://{name}.example.com/.well-known/oauth-protected-resource"
    headers = {"WWW-Authenticate": f'Bearer error="{exc.code}", resource_metadata="{where}"'}
    # The caller learns the code. The detail helps an attacker more than an honest client.
    return JSONResponse({"error": exc.code}, status, headers if status in (401, 403) else {})


def payments_app(keys: KeyRing, clock: Callable[[], float]) -> FastAPI:
    app, gate = FastAPI(), Gate("payments", keys, clock)
    app.state.refunds, app.state.seen = {}, []

    @app.post("/refunds")
    async def refund(request: Request) -> JSONResponse:
        body = await request.json()
        app.state.seen.append(request.headers.get("authorization", ""))
        try:
            claims = gate.admit(request, "refund", body, "refunds:write")
        except Denied as exc:
            return refuse(exc, "payments")
        # A repeat with the same key is the same refund, whoever got impatient on the way.
        key = f"{claims['tenant']}/{request.headers.get('idempotency-key') or claims['jti']}"
        if app.state.refunds.setdefault(key, body) != body:
            return JSONResponse({"error": "key_reused"}, 409)
        return JSONResponse({"refund": key, "cents": body["cents"]})

    return app


def support_app(control: ControlPlane, http: httpx.AsyncClient) -> FastAPI:
    app, gate = FastAPI(), Gate("support-tools", control.keys, control.clock)
    identity = control.register("support-tools")

    @app.get("/.well-known/oauth-protected-resource")
    async def metadata() -> dict[str, Any]:
        return {
            "resource": "https://support-tools.example.com",
            "authorization_servers": ["https://control.example.com"],
            "scopes_supported": sorted(SCOPES.values()),
        }

    async def pay(request: Request, arguments: dict[str, Any]) -> httpx.Response:
        """Never forward the caller's pass. Ask for one that names payments and records us."""
        inbound = Secret(request.headers["authorization"].removeprefix("Bearer "))
        outbound = control.exchange(
            inbound, identity, "payments", "refunds:write", "refund", arguments
        )
        headers = {"Authorization": f"Bearer {outbound.reveal()}"}
        if key := request.headers.get("idempotency-key"):
            headers["Idempotency-Key"] = key
        return await http.post(f"{PAYMENTS_URL}/refunds", json=arguments, headers=headers)

    @app.post("/mcp")
    async def call(request: Request) -> JSONResponse:
        message = await request.json()
        name = message.get("params", {}).get("name")
        if message.get("method") != "tools/call" or name not in SCOPES:
            return JSONResponse({"error": "unknown_tool"}, 400)
        arguments = message["params"].get("arguments", {})
        try:
            claims = gate.admit(request, name, arguments, SCOPES[name])
            order = check_owner(claims, ORDERS.get(arguments.get("order_id", "")))
            if name == "read_order":
                result: dict[str, Any] = {"item": order["item"], "cents": order["cents"]}
            else:
                if not 0 < arguments.get("cents", 0) <= order["cents"]:
                    return JSONResponse({"error": "invalid_amount"}, 422)
                reply = await pay(request, arguments)
                if reply.status_code != 200:
                    return JSONResponse({"error": "payment_failed"}, 502)
                result = reply.json()
        except Denied as exc:
            return refuse(exc, "support-tools")
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "result": {"structuredContent": result, "content": [], "isError": False},
            }
        )

    return app
