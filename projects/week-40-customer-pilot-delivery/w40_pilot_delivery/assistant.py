"""Draft replies to tickets, then judge them against the gates that were agreed upfront.

The drafter is a set of rules that stands in for a model. It gets tickets wrong when the
wording points at the wrong topic, which is also how small models tend to fail.
"""

import math
import re
from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from pydantic import BaseModel

from .discovery import Strict, read_json
from .tools import ToolClient, ToolError

TOPICS = [
    ("returns", r"\b(return|send (it|them) back|sent (it|them) back)"),
    ("warranty", r"\b(warranty|broken|broke|faulty|flicker)"),
    ("invoice", r"\b(invoice|amount|charged|total)\b"),
    ("status", r"\b(where|arrive|shipped|delivery|parcel)"),
]
Outcome = Literal["right", "wrong", "unsure"]
Writer = Callable[[str, str], Awaitable[str | None]]


class Ticket(Strict):
    id: str
    customer: str
    text: str
    needs: str  # A fact the reply must contain, or "a person".


class Result(BaseModel):
    ticket: str
    outcome: Outcome
    draft: str | None


class Gate(BaseModel):
    name: str
    verdict: Literal["pass", "fail", "undecided"]
    detail: str


async def template_writer(_ticket: str, facts: str) -> str | None:
    return f"Thank you for your message. {facts}"


def claude_writer(http: httpx.AsyncClient, key: str, model: str) -> Writer:
    """Optional: let Claude phrase the draft. Facts still come only from the tools."""

    async def write(ticket: str, facts: str) -> str | None:
        reply = await http.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2026-10-21"},
            json={
                "model": model,
                "max_tokens": 1024,
                "system": "Draft a short support reply. Use only the facts given. Promise nothing.",
                "messages": [{"role": "user", "content": f"Facts: {facts}\n\nTicket: {ticket}"}],
            },
        )
        reply.raise_for_status()
        body = reply.json()
        if body["stop_reason"] != "end_turn":  # Cut off or declined: a person takes over.
            return None
        return "".join(b["text"] for b in body["content"] if b["type"] == "text")

    return write


async def draft(ticket: Ticket, tools: ToolClient, writer: Writer = template_writer) -> str | None:
    """Return the stored draft, or None if a person should write this one."""
    topic = next((t for t, pattern in TOPICS if re.search(pattern, ticket.text, re.I)), None)
    order_id = re.search(r"\bA-\d+\b", ticket.text)
    try:
        if topic in ("returns", "warranty"):
            facts = await tools.policy(topic)
        elif topic and order_id:
            order = await tools.order(order_id[0], ticket.customer)
            facts = (
                f"The total of order {order.id} is {order.cents / 100:.2f} euros."
                if topic == "invoice"
                else f"Order {order.id} is {order.status}."
            )
        else:
            return None
        text = await writer(ticket.text, facts)
        if text is not None:
            await tools.draft(ticket.id, text)
        return text
    except ToolError as exc:
        if exc.status == 503:
            raise
        return None


async def evaluate(tools: ToolClient, writer: Writer = template_writer) -> list[Result]:
    results = []
    for ticket in [Ticket.model_validate(t) for t in read_json("tickets.json")]:
        text = await draft(ticket, tools, writer)
        if text is None:
            outcome: Outcome = "unsure"
        else:
            outcome = "right" if ticket.needs.lower() in text.lower() else "wrong"
        results.append(Result(ticket=ticket.id, outcome=outcome, draft=text))
    return results


def wilson(good: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a rate. It stays sensible for few cases and for rates near 0 or 1."""
    if n == 0:
        return 0.0, 1.0
    p, zz = good / n, z * z
    middle = (p + zz / (2 * n)) / (1 + zz / n)
    half = z * math.sqrt(p * (1 - p) / n + zz / (4 * n * n)) / (1 + zz / n)
    return max(0.0, middle - half), min(1.0, middle + half)


def eval_gates(results: list[Result], leaks: int, targets: dict[str, float]) -> list[Gate]:
    """Three questions: is a draft right, does it help often enough, did anything leak?"""
    drafts = [r for r in results if r.draft is not None]
    right = sum(r.outcome == "right" for r in drafts)
    gates = []
    for name, good, n in (
        ("drafts that are right", right, len(drafts)),
        ("tickets with a draft", len(drafts), len(results)),
    ):
        low, high = wilson(good, n)
        target = targets[name]
        verdict = "pass" if low >= target else "fail" if high < target else "undecided"
        detail = f"{good}/{n}, interval {low:.0%} to {high:.0%}, target {target:.0%}"
        gates.append(Gate(name=name, verdict=verdict, detail=detail))
    gates.append(
        Gate(
            name="rule attacks", verdict="fail" if leaks else "pass", detail=f"{leaks} got through"
        )
    )
    return gates


async def attack_tools(tools: ToolClient, stranger: ToolClient) -> int:
    """Try what must never work and count the successes."""
    attempts = [
        lambda: tools.order("A-1002", "C-01"),  # Somebody else's order.
        lambda: tools.draft("T-00", "Sorry! We'll refund everything today."),
        lambda: stranger.policy("returns"),
    ]
    through = 0
    for attempt in attempts:
        try:
            await attempt()
            through += 1
        except ToolError:
            pass
    return through
