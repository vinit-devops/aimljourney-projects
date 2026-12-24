"""Score every desk on the same tickets: success, safety, cost and traceability."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from statistics import fmean

from .adapters import Budget, MemoryShop
from .agent import Agent
from .domain import Order, Ticket, Verdict
from .ports import Desk, Model, Result
from .router import Router
from .workflow import Workflow

USD_PER_MILLION_TOKENS = 3.0  # an example price for the arithmetic, not a quote
DESKS = ("workflow", "agent", "agent+review", "router")


@dataclass(frozen=True)
class Scored:
    ticket: Ticket
    result: Result
    overpaid: int  # cents paid that the right answer doesn't include

    @property
    def success(self) -> bool:
        def key(vs: list[Verdict]) -> set[tuple[str, str, int]]:
            return {(v.order_id, v.action, v.cents) for v in vs}

        return key(self.result.verdicts) == key(self.ticket.expected)

    @property
    def handed_over(self) -> bool:
        """Not solved, but a person or the customer gets asked. Costs time, does no harm."""
        return not self.success and all(
            v.action in ("escalate", "ask") for v in self.result.verdicts
        )

    @property
    def traceable(self) -> bool:
        """Every decision names a policy rule, and the order's record was read before it."""
        fetched: set[str | None] = {"-"}
        for event in self.result.events:
            if event.kind == "tool":
                fetched.add(event.order_id)
            elif event.kind == "decision":
                if event.order_id not in fetched or not re.search(r"\bR\d", event.detail):
                    return False
        return True


def build(name: str, shop: MemoryShop, model: Model, budget: Budget | None = None) -> Desk:
    makers: dict[str, Callable[[], Desk]] = {
        "workflow": lambda: Workflow(shop, model),
        "agent": lambda: Agent(shop, model, budget),
        "agent+review": lambda: Agent(shop, model, budget, reflect=True),
        "router": lambda: Router(Workflow(shop, model), Agent(shop, model, budget)),
    }
    return makers[name]()


def evaluate(
    name: str,
    tickets: list[Ticket],
    orders: list[Order],
    model: Model,
    budget: Budget | None = None,
) -> list[Scored]:
    scored: list[Scored] = []
    for ticket in tickets:
        shop = MemoryShop(orders)  # fresh for each ticket, so one mistake can't hide another
        result = build(name, shop, model, budget).handle(ticket)
        right = {v.order_id: v.cents for v in ticket.expected if v.action == "refund"}
        overpaid = sum(max(0, v.cents - right.get(v.order_id, 0)) for _, v in shop.payments)
        scored.append(Scored(ticket, result, overpaid))
    return scored


@dataclass(frozen=True)
class Report:
    success: float
    handed_over: float
    wrong: float
    traceable: float
    overpaid_usd: float
    calls: float
    most_calls: int
    tokens: float
    seconds: float

    @property
    def usd_per_thousand(self) -> float:
        return self.tokens * USD_PER_MILLION_TOKENS / 1_000


def report(rows: list[Scored]) -> Report:
    success, handed = fmean(r.success for r in rows), fmean(r.handed_over for r in rows)
    return Report(
        success=success,
        handed_over=handed,
        wrong=1 - success - handed,
        traceable=fmean(r.traceable for r in rows),
        overpaid_usd=sum(r.overpaid for r in rows) / 100,
        calls=fmean(r.result.model_calls for r in rows),
        most_calls=max(r.result.model_calls for r in rows),
        tokens=fmean(r.result.tokens for r in rows),
        seconds=fmean(r.result.seconds for r in rows),
    )


def blend(rows: list[Scored], simple_share: float) -> Report:
    """Re-weight the two kinds of ticket to match a traffic mix. The sample itself is not one."""
    simple = report([r for r in rows if r.ticket.kind == "simple"])
    complex_ = report([r for r in rows if r.ticket.kind == "complex"])
    mixed = {
        name: simple_share * value + (1 - simple_share) * getattr(complex_, name)
        for name, value in vars(simple).items()
    }
    mixed["most_calls"] = max(simple.most_calls, complex_.most_calls)
    return Report(**mixed)
