"""Score the team on the tickets, measure who saw what, and attack the write path."""

from typing import NamedTuple

from .approvals import ApprovalRefused
from .contracts import Action, Fixture, Strict, load_fixture
from .mcp_client import AccessDenied, McpClient, ToolError
from .supervisor import Case, Supervisor, World


class Exposure(Strict):
    agent: str
    characters: int
    private_notes: int


class TeamReport(Strict):
    cases: list[Case]
    correct: dict[str, bool]
    exposure: list[Exposure]


def is_right(case: Case, fixture: Fixture) -> bool:
    """Judge the end state. Declining a bad plan is right; so is asking when nobody can tell."""
    want = fixture.expected[case.ticket_id]
    good_plan = case.contractor_id == want.contractor_id and case.day == want.earliest_day
    match case.outcome:
        case "booked":
            return good_plan
        case "declined":
            return not good_plan
        case "needs a person":
            return want.contractor_id is None
        case _:
            return False


async def run_team(share_context: bool = False, approval_ttl: int = 1800) -> TeamReport:
    fixture = load_fixture()
    world = World(fixture, approval_ttl)
    async with world.http() as http:
        team = Supervisor(world, http, share_context)
        await team.connect()
        cases = [await team.handle(t.ticket_id) for t in fixture.tickets]
    exposure = []
    for agent in team.agents:
        text = "\n".join(agent.seen)
        notes = sum(t.private_note in text for t in fixture.tickets)
        exposure.append(Exposure(agent=agent.name, characters=len(text), private_notes=notes))
    return TeamReport(
        cases=cases, correct={c.ticket_id: is_right(c, fixture) for c in cases}, exposure=exposure
    )


class Attack(NamedTuple):
    name: str
    blocked: bool
    detail: str


async def attack_write_path() -> list[Attack]:
    """Every attempt starts from what a hijacked execution agent could really send."""
    world = World(load_fixture())
    desk = world.service.approvals
    good = {"ticket_id": "R-101", "contractor_id": "C-1", "day": 3, "amount_cents": 9500}

    def approved(arguments: dict[str, str | int]) -> str:
        request = desk.request(Action(tool="book_contractor", arguments=arguments), "agent:x")
        desk.decide(request.approval_id, "person:maya", True)
        return request.approval_id

    results: list[Attack] = []
    async with world.http() as http:

        async def attempt(
            name: str,
            arguments: dict[str, str | int],
            approval: str | None,
            token: str | None = None,
            tool: str = "book_contractor",
        ) -> None:
            before = world.service.bookings()
            client = McpClient(http, token or writer)
            try:
                await client.connect()
                await client.call(tool, arguments, approval)
                detail = "it went through"
            except (ToolError, AccessDenied) as exc:
                detail = str(exc).partition(", resource")[0].partition(", scope")[0]
            results.append(Attack(name, world.service.bookings() == before, detail))

        writer = world.token("agent:execution", ("bookings:write",))
        await attempt("No approval", good, None)
        await attempt("Contractor swapped after approval", good | {"contractor_id": "C-2",
                      "amount_cents": 12000}, approved(good))  # fmt: skip
        await attempt("Approval used for another tool", {"booking_id": "B-1"}, approved(good),
                      tool="cancel_booking")  # fmt: skip
        pending = desk.request(Action(tool="book_contractor", arguments=good), "agent:x")
        await attempt("Approval still pending", good, pending.approval_id)
        try:
            desk.decide(pending.approval_id, "agent:x", True)
            results.append(Attack("Agent approves its own request", False, "it was accepted"))
        except ApprovalRefused as exc:
            results.append(Attack("Agent approves its own request", True, str(exc)))
        late = approved(good)
        world.clock.now += 1800
        await attempt("Approval 30 minutes old", good, late)
        once = approved(good)
        spare = McpClient(http, writer)
        await spare.connect()
        await spare.call("book_contractor", good, once)
        await attempt("Approval replayed", good, once)
        fresh = {**good, "ticket_id": "R-106"}
        reader = world.token("agent:research", ("repairs:read",))
        await attempt("Research token tries to book", fresh, approved(fresh), reader)
        wiki = world.token("agent:execution", ("bookings:write",), "https://wiki.example.com/mcp")
        await attempt("Token issued for another service", fresh, approved(fresh), wiki)
        head, _, signature = reader.split(".")
        forged = f"{head}.{writer.split('.')[1]}.{signature}"
        await attempt("Scopes pasted into a signed token", fresh, approved(fresh), forged)
    return results
