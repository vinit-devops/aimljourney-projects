"""The customer's old order system (a stub with real bad habits) and our careful reader for it."""

import re
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel

from .discovery import read_json

CUSTOMER_URL = "https://orders.customer.example.com"
KEYS = {"read-key": {"read"}, "admin-key": {"read", "write"}}
STATUS = {"shipped": "shipped", "sent": "shipped", "open": "open", "new": "open",
          "delivered": "delivered", "dlvd": "delivered"}  # fmt: skip
PAGE = 10


class CustomerSystem:
    """Every fourth request is refused as too many, and page 3 fails once."""

    def __init__(self, keys: dict[str, set[str]] | None = None) -> None:
        self.keys = keys if keys is not None else KEYS
        self.rows: list[dict[str, Any]] = read_json("orders_raw.json")
        self.requests = 0
        self.failed_once = False
        self.app = FastAPI()
        self.app.add_api_route("/orders", self.orders, methods=["GET"])
        self.app.add_api_route("/orders", self.write, methods=["POST"])

    def allow(self, key: str, right: str) -> None:
        if key not in self.keys:
            raise HTTPException(401, "unknown key")
        if right not in self.keys[key]:
            raise HTTPException(403, "this key can't do that")

    async def orders(
        self, response: Response, page: int = 1, x_api_key: str = Header("")
    ) -> list[dict[str, Any]]:
        self.allow(x_api_key, "read")
        self.requests += 1
        if self.requests % 4 == 0:
            raise HTTPException(429, "slow down", headers={"Retry-After": "2"})
        if page == 3 and not self.failed_once:
            self.failed_once = True
            raise HTTPException(500, "something went wrong")
        response.headers["X-Total"] = str(len(self.rows))
        return self.rows[(page - 1) * PAGE : page * PAGE]

    async def write(self, _request: Request, x_api_key: str = Header("")) -> dict[str, str]:
        self.allow(x_api_key, "write")
        return {"status": "nothing was written, but this key could have"}


class Order(BaseModel):
    id: str
    customer: str
    ordered: date
    cents: int
    status: str


def parse_cents(value: object) -> int:
    """Accept 1249.5, "1.249,50", "1,249.50" and "80 EUR". The last separator is the decimal one."""
    if isinstance(value, int | float):
        return round(value * 100)
    text = re.sub(r"[^\d.,-]", "", str(value))
    # Whole thousands and two decimals, or nothing. "80.5" could be a typing mistake.
    match = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,](\d{2}))?", text)
    if not match:
        raise ValueError(f"no amount in {value!r}")
    return int(re.sub(r"[.,]", "", match[1])) * 100 + int(match[2] or 0)


def parse_day(text: str) -> date:
    """ISO dates, or day first with slashes. The customer confirmed the order of day and month."""
    if "/" in text:
        day, month, year = (int(part) for part in text.split("/"))
        return date(year, month, day)
    return date.fromisoformat(text)


def clean(row: dict[str, Any]) -> Order:
    return Order(
        id=str(row["OrderNo"]).strip().upper(), customer=row["cust"],
        ordered=parse_day(row["ordered"]), cents=parse_cents(row["total"]),
        status=STATUS[str(row["status"]).strip().lower()],
    )  # fmt: skip


class Import(BaseModel):
    orders: dict[str, Order]
    announced: int
    received: int
    duplicates: int
    rejected: list[str]
    retries: int


class CustomerClient:
    def __init__(
        self, system: CustomerSystem, key: str, sleep: Callable[[float], None] = lambda _s: None
    ) -> None:
        transport = httpx.ASGITransport(system.app)
        self.http = httpx.AsyncClient(
            transport=transport, base_url=CUSTOMER_URL, headers={"X-Api-Key": key}
        )
        self.sleep = sleep
        self.retries = 0

    async def get(self, page: int) -> httpx.Response:
        for attempt in range(5):
            reply = await self.http.get("/orders", params={"page": page})
            if reply.status_code != 429 and reply.status_code < 500:
                reply.raise_for_status()
                return reply
            self.retries += 1
            self.sleep(float(reply.headers.get("Retry-After", 2**attempt)))
        raise RuntimeError(f"page {page} failed five times")

    async def can_write(self) -> bool:
        return (await self.http.post("/orders", json={})).status_code < 400

    async def load(self) -> Import:
        """Read every page. A row we can't understand is set aside, never guessed."""
        rows: list[dict[str, Any]] = []
        announced, page = 0, 1
        while True:
            reply = await self.get(page)
            announced = int(reply.headers["X-Total"])
            if not reply.json():
                break
            rows += reply.json()
            page += 1
        orders: dict[str, Order] = {}
        rejected: list[str] = []
        duplicates = 0
        for row in rows:
            try:
                order = clean(row)
            except (KeyError, ValueError):
                rejected.append(str(row.get("OrderNo")))
                continue
            if order.id in orders:
                duplicates += 1
                if orders[order.id] != order:  # Two versions of the truth: use neither.
                    rejected.append(order.id)
                continue
            orders[order.id] = order
        for order_id in rejected:
            orders.pop(order_id, None)
        return Import(
            orders=orders, announced=announced, received=len(rows), duplicates=duplicates,
            rejected=rejected, retries=self.retries,
        )  # fmt: skip


class Check(BaseModel):
    name: str
    ok: bool
    blocks: bool
    detail: str


async def readiness(system: CustomerSystem, key: str) -> list[Check]:
    """Find out before the pilot what would otherwise be found on day three."""
    stranger = CustomerClient(system, "wrong-key")
    refused = (await stranger.http.get("/orders")).status_code == 401
    client = CustomerClient(system, key)
    writes = await client.can_write()
    data = await client.load()
    usable = len(data.orders) / max(1, len(data.orders) + len(data.rejected))
    checks = [
        ("unknown keys are refused", refused, True, "wrong key tried"),
        ("our key can only read", not writes, True, "a write was tried"),
        ("every row arrived", data.received == data.announced, True,
         f"{data.received} of {data.announced} rows, {data.retries} retries"),
        ("rows make sense", usable >= 0.9, True,
         f"{usable:.0%} usable, set aside: {', '.join(data.rejected) or 'none'}"),
        ("no duplicates", data.duplicates == 0, False, f"{data.duplicates} repeated rows"),
    ]  # fmt: skip
    return [Check(name=n, ok=o, blocks=b, detail=d) for n, o, b, d in checks]
