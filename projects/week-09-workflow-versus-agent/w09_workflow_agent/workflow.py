"""The fixed workflow. One model call reads the reason, and code decides everything else."""

import re

from .adapters import charge
from .domain import Order, Ticket, Verdict, assess
from .ports import Event, Model, Result, Shop

ORDER_ID = re.compile(r"PP-\d+")


class Workflow:
    name = "workflow"

    def __init__(self, shop: Shop, model: Model) -> None:
        self.shop, self.model = shop, model

    def handle(self, ticket: Ticket) -> Result:
        result = Result()
        reason = self.model.read(ticket.text)
        charge(result, ticket.text, reason)
        result.events.append(Event("model", f"reason: {reason}"))
        if reason == "other":
            return self._finish(
                result,
                ticket,
                Verdict(order_id="-", action="escalate"),
                "R3 no rule covers this request",
            )
        order = self._find_order(ticket, result)
        if isinstance(order, Verdict):
            return self._finish(result, ticket, order, "R0 one order could not be settled")
        verdict, rule = assess(order, ticket, reason)
        return self._finish(result, ticket, verdict, rule)

    def _find_order(self, ticket: Ticket, result: Result) -> Order | Verdict:
        """Settle on one order, or say why not. Two orders in a ticket go to a person."""
        ids = sorted(set(ORDER_ID.findall(ticket.text)))
        if len(ids) > 1:
            return Verdict(order_id="-", action="escalate")
        found = [self.shop.order(ids[0])] if ids else self.shop.orders_for(ticket.email)
        orders = [o for o in found if o]
        for order in orders:
            result.events.append(Event("tool", "order record", order.id))
        return orders[0] if len(orders) == 1 else Verdict(order_id="-", action="ask")

    def _finish(self, result: Result, ticket: Ticket, verdict: Verdict, rule: str) -> Result:
        result.verdicts = [verdict]
        result.events.append(Event("decision", f"{verdict.action}: {rule}", verdict.order_id))
        if verdict.action == "refund":
            self.shop.pay(ticket.id, verdict)
        return result
