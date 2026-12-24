"""An MCP-style server over HTTP, following the message shapes of MCP revision 2025-11-25.

Implemented: initialize, notifications/initialized, ping, tools/list and tools/call, each as one
HTTP POST with one JSON reply. The README lists what is left out.
"""

import json
from collections.abc import Callable
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .approvals import ApprovalRefused
from .tokens import ISSUER, Claims, InvalidToken, verify
from .tools import RepairService, Tool, ToolFailure

PROTOCOL = "2025-11-25"
AUDIENCE = "https://repairs.example.com/mcp"
METADATA = "https://repairs.example.com/.well-known/oauth-protected-resource/mcp"
APPROVAL_META = "com.example/approval-id"  # Our own extension. MCP does not define approvals.
ALLOWED_ORIGINS = {"https://desk.example.com"}


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Message(BaseModel):
    jsonrpc: Literal["2.0"]
    id: int | str | None = None
    method: str
    params: dict[str, Any] = {}


class CallParams(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    arguments: dict[str, Any] = {}
    meta: dict[str, Any] = Field(default={}, alias="_meta")


def challenge(status: int, error: str | None, scope: str | None = None) -> Response:
    """Tell the client how to get access, without saying more than it needs."""
    parts = [f'resource_metadata="{METADATA}"']
    if error:
        parts.insert(0, f'error="{error}"')
    if scope:
        parts.append(f'scope="{scope}"')
    return Response(status_code=status, headers={"WWW-Authenticate": "Bearer " + ", ".join(parts)})


def tool_result(body: BaseModel) -> dict[str, Any]:
    data = body.model_dump()
    # The text copy is for clients that do not read structuredContent.
    text = {"type": "text", "text": json.dumps(data)}
    return {"content": [text], "structuredContent": data, "isError": False}


def tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def validation_text(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def create_app(service: RepairService, key: bytes, clock: Callable[[], int]) -> FastAPI:
    app = FastAPI(openapi_url=None)

    def authenticate(request: Request) -> Claims | None:
        kind, _, token = request.headers.get("authorization", "").partition(" ")
        return verify(key, token, AUDIENCE, clock()) if kind.lower() == "bearer" else None

    def call_tool(tool: Tool, call: CallParams) -> dict[str, Any]:
        approval = call.meta.get(APPROVAL_META)
        try:
            result = service.call(
                tool, call.arguments, approval if approval is None else str(approval)
            )
        except ValidationError as exc:
            return tool_error(f"invalid arguments: {validation_text(exc)}")
        except (ApprovalRefused, ToolFailure) as exc:
            return tool_error(str(exc))
        return tool_result(result)

    def dispatch(message: Message, claims: Claims) -> dict[str, Any] | Response:
        match message.method:
            case "initialize":
                # If the client asked for another revision, it decides whether ours is acceptable.
                return {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "repair-desk", "version": "1.0.0"},
                }
            case "ping":
                return {}
            case "tools/list":
                visible = [t for t in service.tools.values() if t.scope in claims.scopes]
                return {"tools": [t.describe() for t in visible]}
            case "tools/call":
                try:
                    call = CallParams.model_validate(message.params)
                except ValidationError as exc:
                    raise RpcError(-32602, validation_text(exc)) from exc
                tool = service.tools.get(call.name)
                if tool is None:
                    raise RpcError(-32602, f"Unknown tool: {call.name}")
                if tool.scope not in claims.scopes:
                    return challenge(403, "insufficient_scope", tool.scope)
                return call_tool(tool, call)
        raise RpcError(-32601, f"Method not found: {message.method}")

    @app.get("/.well-known/oauth-protected-resource/mcp")
    async def metadata() -> dict[str, Any]:
        scopes = sorted({t.scope for t in service.tools.values()})
        return {
            "resource": AUDIENCE,
            "authorization_servers": [ISSUER],
            "scopes_supported": scopes,
        }

    @app.post("/mcp")
    async def endpoint(request: Request) -> Response:
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return Response(status_code=403)  # Stops a web page from driving a local server.
        try:
            claims = authenticate(request)
        except InvalidToken:
            return challenge(401, "invalid_token")
        if claims is None:
            return challenge(401, None, "repairs:read")
        message_id: int | str | None = None
        try:
            try:
                body = json.loads(await request.body())
            except ValueError as exc:
                raise RpcError(-32700, "Parse error") from exc
            try:
                message = Message.model_validate(body)
            except ValidationError as exc:
                raise RpcError(-32600, "Invalid request") from exc
            version = request.headers.get("mcp-protocol-version")
            if message.method != "initialize" and version != PROTOCOL:
                return JSONResponse({"error": f"this server speaks {PROTOCOL}"}, 400)
            if message.id is None:
                return Response(status_code=202)  # A notification never gets a reply.
            message_id = message.id
            result = dispatch(message, claims)
        except RpcError as exc:
            error = {"code": exc.code, "message": str(exc)}
            return JSONResponse({"jsonrpc": "2.0", "id": message_id, "error": error})
        if isinstance(result, Response):
            return result
        return JSONResponse({"jsonrpc": "2.0", "id": message_id, "result": result})

    return app
