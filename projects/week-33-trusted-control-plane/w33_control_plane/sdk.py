"""A small typed client that makes the safe way the easy way."""

import asyncio
import ipaddress
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from .tokens import Secret

PassSource = Callable[[str, dict[str, Any]], Secret]
BUSY = {429, 503}


class InsecureAddress(ValueError):
    pass


@dataclass
class ToolError(Exception):
    """Carries a status and a code. Never a header, a body or a pass."""

    status: int
    code: str

    def __str__(self) -> str:
        return f"{self.status} {self.code}"


def check_address(url: str) -> str:
    """HTTPS always. Plain HTTP only when the bytes never leave this machine."""
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password:
        raise InsecureAddress("give a host, and never credentials inside the address")
    if parts.scheme == "https":
        return url.rstrip("/")
    try:
        local = ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        local = parts.hostname == "localhost"
    if parts.scheme != "http" or not local:
        raise InsecureAddress(f"refusing {parts.scheme or 'no scheme'} for {parts.hostname}")
    return url.rstrip("/")


def may_retry(read_only: bool, key: str | None, error: httpx.TransportError | None) -> bool:
    """After a timeout nobody knows if the work happened. Repeat only what is safe to repeat."""
    never_sent = isinstance(error, httpx.ConnectError)
    return read_only or key is not None or never_sent


class ToolClient:
    def __init__(
        self,
        base_url: str,
        passes: PassSource,
        transport: httpx.AsyncBaseTransport | None = None,
        attempts: int = 3,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.base_url, self.attempts = check_address(base_url), attempts
        self._passes, self._sleep = passes, sleep
        # Following a redirect could carry the request to a host nobody checked.
        self._http = httpx.AsyncClient(
            transport=transport, timeout=10.0, follow_redirects=False, trust_env=False
        )

    def __repr__(self) -> str:
        return f"ToolClient({self.base_url!r})"

    async def __aenter__(self) -> "ToolClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def call(
        self,
        tool: str,
        arguments: dict[str, Any],
        *,
        read_only: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """`read_only` is your promise about the tool, not a hint taken from the server."""
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        failure = ToolError(0, "no_attempt")
        for attempt in range(self.attempts):
            # A fresh pass each time: one that changes something works only once.
            headers = {"Authorization": f"Bearer {self._passes(tool, arguments).reveal()}"}
            if idempotency_key:
                headers["Idempotency-Key"] = idempotency_key
            error: httpx.TransportError | None = None
            try:
                reply = await self._http.post(f"{self.base_url}/mcp", json=message, headers=headers)
            except httpx.TransportError as exc:
                error, failure = exc, ToolError(0, type(exc).__name__)
            else:
                if reply.status_code == 200:
                    return reply.json()["result"]["structuredContent"]
                failure = ToolError(reply.status_code, _code(reply))
                if reply.status_code not in BUSY:
                    raise failure
            if not may_retry(read_only, idempotency_key, error):
                break
            if attempt + 1 < self.attempts:
                await self._sleep(0.2 * 2**attempt)
        # `from None`: the original error holds the request, and the request holds the pass.
        raise failure from None


def _code(reply: httpx.Response) -> str:
    try:
        return str(reply.json()["error"])[:60]
    except (ValueError, KeyError, TypeError):
        return "unexpected_response"
