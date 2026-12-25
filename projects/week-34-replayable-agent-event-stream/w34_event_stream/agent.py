"""A scripted stand-in for an agent. No model is called and its words are fixed."""

import asyncio

from .schema import Json, Payload, RunFailed, RunFinished, RunStarted, StepFinished, StepStarted
from .store import Store
from .stream import Broker

STEPS: list[tuple[str, str, int, Json]] = [
    ("plan", "Three things to check", 180, {"tool": None}),
    ("order", "Order found, delivered 9 days ago", 95, {"tool": "orders.get", "order": "A-1042"}),
    (
        "policy",
        "Inside the 30-day window",
        412,
        {"tool": "policy.search", "document": "returns-v7"},
    ),
]


async def run_agent(
    store: Store, broker: Broker, run_id: str, goal: str, delay: float = 0.0
) -> None:
    def emit(kind: str, payload: Payload, audit: Json | None = None) -> None:
        # Commit first, publish second. A crash in between costs latency and loses nothing.
        broker.publish(store.append(run_id, kind, payload, audit))

    emit("run.started", RunStarted(goal=goal))
    if "explode" in goal:  # Lets you watch a failed run.
        emit("run.failed", RunFailed(reason="the order service did not answer"), {"tool": "orders"})
        return
    for number, (name, summary, tokens, audit) in enumerate(STEPS, 1):
        emit("step.started", StepStarted(step=number, name=name))
        await asyncio.sleep(delay)
        done = StepFinished(step=number, name=name, summary=summary, tokens=tokens)
        emit("step.finished", done, audit)
        await asyncio.sleep(0)
    emit("run.finished", RunFinished(summary="Refund drafted for review"), {"refund": "draft"})
