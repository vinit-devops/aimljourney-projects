"""The refund rules and the types both designs share. Nothing here knows about models."""

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
TODAY = date(2026, 5, 20)
RETURN_DAYS, DAMAGE_DAYS, APPROVAL_CENTS = 30, 90, 20_000
Action = Literal["refund", "decline", "wait", "ask", "escalate"]
Reason = Literal["changed_mind", "damaged", "not_arrived", "other"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Item(Strict):
    name: str
    cents: int
    digital: bool


class Order(Strict):
    id: str
    email: str
    placed: date
    delivered: date | None
    parcel: Literal["delivered", "in_transit", "lost"]
    refunded: int
    items: list[Item]


class Verdict(Strict):
    """What to do about one order. An order id of "-" means the whole ticket."""

    order_id: str
    action: Action
    cents: int = 0


class Ticket(Strict):
    id: str
    kind: Literal["simple", "complex"]
    email: str
    text: str
    photo: bool
    expected: list[Verdict]


def assess(
    order: Order, ticket: Ticket, reason: Reason, items: list[str] | None = None
) -> tuple[Verdict, str]:
    """Apply the written policy to one order. Returns the verdict and the rule that decided it."""
    chosen = [i for i in order.items if items is None or i.name in items]
    total = sum(i.cents for i in chosen)

    def verdict(action: Action, rule: str, cents: int = 0) -> tuple[Verdict, str]:
        return Verdict(order_id=order.id, action=action, cents=cents), rule

    if order.email != ticket.email:
        return verdict("escalate", "R1 order belongs to another customer")
    if order.refunded >= sum(i.cents for i in order.items):
        return verdict("decline", "R2 already refunded")
    if reason == "other" or not chosen:
        return verdict("escalate", "R3 no rule covers this request")
    if reason == "not_arrived":
        if order.parcel == "in_transit":
            return verdict("wait", "R4 parcel is on its way")
        if order.parcel == "delivered":
            return verdict("escalate", "R4 carrier says delivered")
    elif any(i.digital for i in chosen):
        return verdict("decline", "R5 downloads can't be returned")
    elif order.delivered is None:
        return verdict("wait", "R4 parcel is on its way")
    else:
        age = (TODAY - order.delivered).days
        limit = DAMAGE_DAYS if reason == "damaged" else RETURN_DAYS
        if age > limit:
            return verdict("decline", f"R6 outside the {limit}-day window")
        if reason == "damaged" and not ticket.photo:
            return verdict("ask", "R7 damage needs a photo")
    if total > APPROVAL_CENTS:
        return verdict("escalate", "R8 amount needs approval")
    return verdict("refund", "R9 refund allowed", total)


def load_tickets(path: Path = FIXTURES / "tickets.json") -> list[Ticket]:
    return [Ticket.model_validate(t) for t in json.loads(path.read_text())]


def load_orders(path: Path = FIXTURES / "orders.json") -> list[Order]:
    return [Order.model_validate(o) for o in json.loads(path.read_text())]
