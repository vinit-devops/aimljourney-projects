"""Ports: the small interfaces the refund desk needs. Adapters elsewhere fill them in.

`Desk` is the strategy interface. The evaluator only knows this one, so a workflow, an agent or
a mix of the two can be swapped without touching anything else.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from .domain import Order, Reason, Ticket, Verdict

Message = dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Event:
    kind: str  # model, tool, decision, stop
    detail: str
    order_id: str | None = None


@dataclass
class Result:
    """What a desk decided, what it used and how it got there."""

    verdicts: list[Verdict] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    model_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    stopped: str | None = None  # which budget ran out


class Shop(Protocol):
    def order(self, order_id: str) -> Order | None: ...
    def orders_for(self, email: str) -> list[Order]: ...
    def parcel(self, order_id: str) -> str | None: ...
    def pay(self, ticket_id: str, verdict: Verdict) -> None: ...


class Model(Protocol):
    """A language model reduced to the three jobs this project gives it."""

    def read(self, text: str) -> Reason: ...
    def next_call(self, messages: list[Message]) -> ToolCall: ...
    def review(self, messages: list[Message], draft: list[Verdict]) -> list[str]: ...


class Desk(Protocol):
    name: str

    def handle(self, ticket: Ticket) -> Result: ...
