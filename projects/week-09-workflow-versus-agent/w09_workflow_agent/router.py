"""The mixed design: plain tickets take the workflow, the rest go to the agent."""

import re

from .domain import Ticket
from .ports import Desk, Event, Result
from .workflow import ORDER_ID


class Router:
    name = "router"

    def __init__(self, workflow: Desk, agent: Desk) -> None:
        self.workflow, self.agent = workflow, agent

    def handle(self, ticket: Ticket) -> Result:
        chosen, why = self.choose(ticket)
        result = chosen.handle(ticket)
        result.events.insert(0, Event("route", f"{chosen.name}: {why}"))
        return result

    def choose(self, ticket: Ticket) -> tuple[Desk, str]:
        """Plain code, so the choice costs nothing and can be explained."""
        ids = set(ORDER_ID.findall(ticket.text))
        if len(ids) > 1:
            return self.agent, "several orders"
        if ids and any(not re.fullmatch(r"PP-\d{4}", i) for i in ids):
            return self.agent, "order number looks mistyped"
        if re.search(r"\b(only|just) the\b", ticket.text.lower()):
            return self.agent, "part of an order"
        return self.workflow, "one plain request"
