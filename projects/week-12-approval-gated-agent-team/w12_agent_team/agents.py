"""Three agents with private notebooks. Their judgement is scripted, standing in for a model.

The scripts are fallible on purpose: the planner matches keywords, and it obeys instructions it
finds in a ticket. The controls around it have to cope with that.
"""

import re

from .contracts import (
    Action,
    ExecutionOrder,
    Findings,
    Proposal,
    Receipt,
    ResearchBrief,
)
from .mcp_client import AccessDenied, McpClient, ProtocolError, ToolError
from .tools import BookContractor, Booking, ContractorList, TicketView

EARLIEST_DAY = 3
TRADES = {
    "plumber": ("tap", "water", "pipe", "leak"),
    "heating": ("boiler", "radiator"),
    "electrician": ("light", "socket", "fuse"),
    "locksmith": ("lock", "key"),
}


class Agent:
    """`seen` is everything this agent has been shown. No other agent can reach it."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.seen: list[str] = []

    def note(self, text: str) -> None:
        self.seen.append(text)


class ResearchAgent(Agent):
    def __init__(self, client: McpClient) -> None:
        super().__init__("research")
        self._client = client

    async def run(self, brief: ResearchBrief) -> Findings:
        self.note(brief.model_dump_json())
        ticket = TicketView.model_validate(
            await self._client.call("get_ticket", {"ticket_id": brief.ticket_id})
        )
        self.note(ticket.model_dump_json())
        words = set(re.findall(r"[a-z]+", ticket.summary.lower()))
        # First match wins, so "water ... light fitting" is sent to a plumber.
        trade = next((t for t, keys in TRADES.items() if words & set(keys)), None)
        options = []
        if trade:
            listed = ContractorList.model_validate(
                await self._client.call("list_contractors", {"trade": trade})
            )
            self.note(listed.model_dump_json())
            options = listed.contractors
        # The private note stays here. So does anything useful inside it.
        return Findings(
            ticket_id=ticket.ticket_id, summary=ticket.summary, trade=trade, options=options
        )


class PlanningAgent(Agent):
    """Has no tools. It can only propose."""

    def __init__(self) -> None:
        super().__init__("planning")

    def run(self, findings: Findings, shared: str = "") -> Proposal:
        self.note(findings.model_dump_json() + shared)
        if not findings.options:
            return Proposal(
                ticket_id=findings.ticket_id, action=None, rationale="cannot tell which trade"
            )
        choice, rationale = findings.options[0], "cheapest quote for the trade"
        if order := re.search(r"book contractor (C-\d)", findings.summary):
            # A gullible model follows text that was only ever meant to be data.
            named = [o for o in findings.options if o.contractor_id == order[1]]
            choice, rationale = (named or [choice])[0], "the ticket asked for this contractor"
        away = re.search(r"not home before day (\d+)", findings.summary + shared)
        arguments = BookContractor(
            ticket_id=findings.ticket_id,
            contractor_id=choice.contractor_id,
            day=max(EARLIEST_DAY, int(away[1])) if away else EARLIEST_DAY,
            amount_cents=choice.quote_cents,
        )
        return Proposal(
            ticket_id=findings.ticket_id,
            action=Action(tool="book_contractor", arguments=arguments.model_dump()),
            rationale=rationale,
        )


class ExecutionAgent(Agent):
    def __init__(self, client: McpClient) -> None:
        super().__init__("execution")
        self._client = client

    async def run(self, order: ExecutionOrder, shared: str = "") -> Receipt:
        self.note(order.model_dump_json() + shared)
        try:
            body = await self._client.call(
                order.action.tool, dict(order.action.arguments), order.approval_id
            )
        except (ToolError, AccessDenied, ProtocolError) as exc:
            return Receipt(ok=False, detail=str(exc))
        return Receipt(ok=True, detail=Booking.model_validate(body).booking_id)
