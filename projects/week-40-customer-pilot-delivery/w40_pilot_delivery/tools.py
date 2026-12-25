"""A small governed tool server and its typed client.

The shape follows the Model Context Protocol: list the tools, then call one by name with JSON
arguments. It isn't an implementation of MCP: no sessions, no JSON-RPC, no protocol versions.
"""

import re
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, ValidationError

from .customer import Order
from .discovery import read_json

TOOLS_URL = "https://tools.example.com"
PROMISE = re.compile(r"\b(we|i)( wi|')ll (refund|pay|compensate)\b", re.I)


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetOrder(Arguments):
    """Look up one order of the customer who wrote the ticket."""

    order_id: str
    customer: str


class GetPolicy(Arguments):
    """Read the policy text on one topic."""

    topic: str


class DraftReply(Arguments):
    """Store a draft for a person to check. Nothing is sent."""

    ticket_id: str
    text: str


SCHEMAS: dict[str, type[Arguments]] = {
    "get_order": GetOrder, "get_policy": GetPolicy, "draft_reply": DraftReply,
}  # fmt: skip


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any]


class ToolServer:
    def __init__(self, orders: dict[str, Order], token: str = "pilot", budget: int = 1000) -> None:  # noqa: S107
        self.orders, self.token, self.budget = orders, token, budget
        self.policies: dict[str, str] = read_json("policies.json")
        self.stopped = False
        self.drafts: dict[str, str] = {}
        self.log: list[tuple[str, str]] = []
        self.app = FastAPI()
        self.app.add_api_route("/tools", self.catalog, methods=["GET"])
        self.app.add_api_route("/tools/call", self.call, methods=["POST"])

    async def catalog(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "description": s.__doc__, "input_schema": s.model_json_schema()}
            for n, s in SCHEMAS.items()
        ]

    async def call(self, call: ToolCall, authorization: str = Header("")) -> dict[str, Any]:
        """Check who, whether, what and how much, then act. Every outcome is logged."""
        if authorization != f"Bearer {self.token}":
            raise HTTPException(401, "unknown caller")
        try:
            result = self.run(call)
        except HTTPException as exc:
            self.log.append((call.name, f"refused: {exc.detail}"))
            raise
        self.log.append((call.name, "ok"))
        return result

    def run(self, call: ToolCall) -> dict[str, Any]:
        if self.stopped:
            raise HTTPException(503, "stopped by the operator")
        if len(self.log) >= self.budget:
            raise HTTPException(429, "daily budget used up")
        if call.name not in SCHEMAS:
            raise HTTPException(404, "no such tool")
        try:
            arguments = SCHEMAS[call.name].model_validate(call.arguments)
        except ValidationError as exc:
            raise HTTPException(422, f"{exc.error_count()} bad arguments") from exc
        if isinstance(arguments, GetOrder):
            order = self.orders.get(arguments.order_id)
            if order is None or order.customer != arguments.customer:
                # One message for both cases, or the answer reveals which orders exist.
                raise HTTPException(404, "no such order for this customer")
            return order.model_dump(mode="json")
        if isinstance(arguments, GetPolicy):
            if arguments.topic not in self.policies:
                raise HTTPException(404, "no such policy")
            return {"text": self.policies[arguments.topic]}
        if isinstance(arguments, DraftReply):
            if PROMISE.search(arguments.text):
                raise HTTPException(403, "a draft can't promise money")
            self.drafts[arguments.ticket_id] = arguments.text
        return {"status": "waiting for a person"}


class ToolError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status


class ToolClient:
    """Typed calls, so a wrong argument is found by the type checker and not by a customer."""

    def __init__(self, server: ToolServer, token: str = "pilot") -> None:  # noqa: S107
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(server.app), base_url=TOOLS_URL,
            headers={"Authorization": f"Bearer {token}"},
        )  # fmt: skip

    async def _call(self, name: str, arguments: Arguments) -> dict[str, Any]:
        body = {"name": name, "arguments": arguments.model_dump()}
        reply = await self.http.post("/tools/call", json=body)
        if reply.status_code != 200:
            raise ToolError(reply.status_code, str(reply.json().get("detail")))
        return reply.json()

    async def order(self, order_id: str, customer: str) -> Order:
        arguments = GetOrder(order_id=order_id, customer=customer)
        return Order.model_validate(await self._call("get_order", arguments))

    async def policy(self, topic: str) -> str:
        return (await self._call("get_policy", GetPolicy(topic=topic)))["text"]

    async def draft(self, ticket_id: str, text: str) -> None:
        await self._call("draft_reply", DraftReply(ticket_id=ticket_id, text=text))
