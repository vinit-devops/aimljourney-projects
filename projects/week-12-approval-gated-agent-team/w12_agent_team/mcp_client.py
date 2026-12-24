"""The client side: one instance per agent, each with its own token."""

from typing import Any

import httpx

from .mcp_server import APPROVAL_META, PROTOCOL


class AccessDenied(Exception):
    """HTTP 401 or 403. A model cannot fix this by changing its arguments."""


class ProtocolError(Exception):
    """The server did not understand the request."""


class ToolError(Exception):
    """The tool ran its checks and refused. The message is useful to the agent."""


class McpClient:
    def __init__(self, http: httpx.AsyncClient, token: str) -> None:
        self._http = http
        self._next_id = 0
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }

    async def connect(self) -> dict[str, Any]:
        info = await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "repair-team", "version": "1.0.0"},
            },
        )
        if info["protocolVersion"] != PROTOCOL:
            raise ProtocolError(f"server speaks {info['protocolVersion']}")
        self._headers["MCP-Protocol-Version"] = PROTOCOL
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info

    async def list_tools(self) -> list[dict[str, Any]]:
        return (await self._request("tools/list", {}))["tools"]

    async def call(
        self, name: str, arguments: dict[str, Any], approval_id: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"name": name, "arguments": arguments}
        if approval_id:
            params["_meta"] = {APPROVAL_META: approval_id}
        result = await self._request("tools/call", params)
        if result.get("isError"):
            raise ToolError(result["content"][0]["text"])
        return result["structuredContent"]

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        response = await self._post(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        )
        body = response.json()
        if body.get("id") != self._next_id:
            raise ProtocolError("the reply belongs to another request")
        if "error" in body:
            raise ProtocolError(f"{body['error']['code']}: {body['error']['message']}")
        return body["result"]

    async def _post(self, message: dict[str, Any]) -> httpx.Response:
        response = await self._http.post("/mcp", json=message, headers=self._headers)
        if response.status_code in (401, 403):
            raise AccessDenied(
                f"{response.status_code} {response.headers.get('www-authenticate', '')}".strip()
            )
        if response.is_error:
            raise ProtocolError(f"HTTP {response.status_code}")
        return response
