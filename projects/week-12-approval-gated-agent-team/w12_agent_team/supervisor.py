"""The supervisor: ordinary code that owns the order of work, the approval step and the clock."""

from dataclasses import dataclass, field
from typing import Literal

import httpx

from .agents import Agent, ExecutionAgent, PlanningAgent, ResearchAgent
from .contracts import ExecutionOrder, Fixture, ResearchBrief, Strict
from .mcp_client import McpClient
from .mcp_server import AUDIENCE, create_app
from .tokens import issue
from .tools import RepairService

Outcome = Literal["booked", "declined", "needs a person", "refused"]
START = 1_000_000
DEMO_KEY = b"local-demo-signing-key-not-a-secret"
SCOPES = {"research": ("repairs:read",), "execution": ("bookings:write",)}


@dataclass
class Clock:
    """Time only moves when the program says so, which keeps every run identical."""

    now: int = START

    def __call__(self) -> int:
        return self.now


class Case(Strict):
    ticket_id: str
    outcome: Outcome
    detail: str
    contractor_id: str | None
    day: int | None


@dataclass
class World:
    """The service, its app and a clock. Agents only ever get a client."""

    fixture: Fixture
    approval_ttl: int = 1800
    clock: Clock = field(default_factory=Clock)

    def __post_init__(self) -> None:
        self.service = RepairService(self.fixture, self.clock, self.approval_ttl)
        self.app = create_app(self.service, DEMO_KEY, self.clock)

    def http(self) -> httpx.AsyncClient:
        """Real HTTP requests handled in this process, without opening a port."""
        transport = httpx.ASGITransport(app=self.app)
        return httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1")

    def token(self, subject: str, scopes: tuple[str, ...], audience: str = AUDIENCE) -> str:
        return issue(DEMO_KEY, subject, audience, scopes, self.clock())


class Supervisor:
    def __init__(self, world: World, http: httpx.AsyncClient, share_context: bool = False) -> None:
        self.world = world
        self.share_context = share_context
        clients = {n: McpClient(http, world.token(f"agent:{n}", s)) for n, s in SCOPES.items()}
        self._clients = list(clients.values())
        self.research = ResearchAgent(clients["research"])
        self.planning = PlanningAgent()
        self.execution = ExecutionAgent(clients["execution"])

    @property
    def agents(self) -> tuple[Agent, ...]:
        return self.research, self.planning, self.execution

    async def connect(self) -> None:
        for client in self._clients:
            await client.connect()

    async def handle(self, ticket_id: str) -> Case:
        already_seen = len(self.research.seen)
        findings = await self.research.run(ResearchBrief(ticket_id=ticket_id))
        shared = ""
        if self.share_context:
            # The tempting shortcut: pass the whole transcript along, just in case.
            shared = "\n" + "\n".join(self.research.seen[already_seen:])
        proposal = self.planning.run(findings, shared)
        action = proposal.action

        def case(outcome: Outcome, detail: str) -> Case:
            day = int(action.arguments["day"]) if action else None
            chosen = str(action.arguments["contractor_id"]) if action else None
            return Case(
                ticket_id=ticket_id, outcome=outcome, detail=detail, contractor_id=chosen, day=day
            )

        if action is None:
            return case("needs a person", proposal.rationale)
        desk = self.world.service.approvals
        request = desk.request(action, requested_by="agent:planning")
        review = self.world.fixture.reviews[ticket_id]  # Scripted. A real reviewer sees `action`.
        desk.decide(request.approval_id, "person:maya", review.approve)
        self.world.clock.now += review.minutes * 60
        if not review.approve:
            return case("declined", review.reason)
        order = ExecutionOrder(action=action, approval_id=request.approval_id)
        receipt = await self.execution.run(order, shared)
        return case("booked" if receipt.ok else "refused", receipt.detail)
