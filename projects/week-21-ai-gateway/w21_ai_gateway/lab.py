"""Set up a complete gateway in a temporary folder and break it in controlled ways."""

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from .app import create_app
from .contracts import Platform, load_platform
from .gateway import Gateway
from .ledger import Ledger
from .providers import Fault, ScriptedProvider

ANSWER = "You can return the lamp within thirty days if it is unused"


class ManualClock:
    """Time that moves only when a test or the demo says so."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Lab:
    gateway: Gateway
    managed: ScriptedProvider
    own: ScriptedProvider
    clock: ManualClock
    client: httpx.AsyncClient

    def script(self, managed: list[Fault], own: list[Fault] | None = None) -> None:
        self.managed.faults = deque(managed)
        self.own.faults = deque(own or [])

    async def chat(
        self, tenant: str = "northwind", key: str | None = None, **body: object
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer demo-key-{tenant}"}
        if key:
            headers["Idempotency-Key"] = key
        question = {"role": "user", "content": "Can I return a lamp?"}
        payload = {"model": "support-chat", "messages": [question], **body}
        return await self.client.post("/v1/chat", json=payload, headers=headers)


@asynccontextmanager
async def lab(platform: Platform | None = None, reserve: bool = True) -> AsyncIterator[Lab]:
    with TemporaryDirectory() as folder:
        clock = ManualClock()
        managed, own = ScriptedProvider(ANSWER), ScriptedProvider(ANSWER + " (own model)")
        gateway = Gateway(
            platform or load_platform(),
            Ledger(Path(folder) / "gateway.db"),
            {"managed": managed, "self-hosted": own},
            clock,
            idle_timeout=0.2,
            reserve=reserve,
        )
        transport = httpx.ASGITransport(app=create_app(gateway))
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            yield Lab(gateway, managed, own, clock, client)


@dataclass(frozen=True)
class Burst:
    accepted: int
    refused: int
    spent: int
    budget: int


async def burst(requests: int, budget: int, max_output_tokens: int, reserve: bool) -> Burst:
    """Send many requests that are all undecided at the same moment.

    The fake provider holds every accepted call until all requests have been accepted or
    refused, which is the worst case for a budget and also makes the result repeatable.
    """
    platform = load_platform()
    tenants = [
        t.model_copy(update={"budget_nanodollars": budget, "bucket_size": requests})
        for t in platform.tenants
    ]
    async with lab(platform.model_copy(update={"tenants": tenants}), reserve) as setup:
        setup.managed.gate = asyncio.Event()
        setup.gateway.idle_timeout = 60
        tasks = [
            asyncio.create_task(setup.chat(max_output_tokens=max_output_tokens))
            for _ in range(requests)
        ]
        while setup.managed.calls + sum(t.done() for t in tasks) < requests:  # noqa: ASYNC110 - two sources
            await asyncio.sleep(0.001)
        setup.managed.gate.set()
        statuses = [r.status_code for r in await asyncio.gather(*tasks)]
        spent = sum(setup.gateway.ledger.usage("northwind").values())
    return Burst(statuses.count(200), statuses.count(402), spent, budget)
