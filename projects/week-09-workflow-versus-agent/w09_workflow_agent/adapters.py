"""In-memory shop, a meter for tokens and simulated time, and execution budgets."""

import json
from dataclasses import dataclass

from .domain import Order, Verdict
from .ports import Result


class MemoryShop:
    def __init__(self, orders: list[Order]) -> None:
        self._orders = {o.id: o for o in orders}
        self.payments: list[tuple[str, Verdict]] = []

    def order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    def orders_for(self, email: str) -> list[Order]:
        return [o for o in self._orders.values() if o.email == email]

    def parcel(self, order_id: str) -> str | None:
        order = self.order(order_id)
        return order.parcel if order else None

    def pay(self, ticket_id: str, verdict: Verdict) -> None:
        self.payments.append((ticket_id, verdict))


@dataclass(frozen=True)
class Budget:
    turns: int = 10
    tokens: int = 12_000
    seconds: float = 30.0


def charge(result: Result, sent: object, received: object) -> None:
    """Meter one model call. Four characters per token is a rough planning figure.

    Time is simulated: half a second to start, then 5,000 tokens a second in and 50 out.
    """
    tokens_in, tokens_out = (max(1, len(json.dumps(v, default=str)) // 4) for v in (sent, received))
    result.model_calls += 1
    result.tokens += tokens_in + tokens_out
    result.seconds += 0.5 + tokens_in / 5_000 + tokens_out / 50


def over_budget(result: Result, budget: Budget) -> str | None:
    """Check before each model call, because a check afterwards has already spent the money."""
    if result.model_calls >= budget.turns:
        return "turns"
    if result.tokens >= budget.tokens:
        return "tokens"
    if result.seconds >= budget.seconds:
        return "time"
    return None
