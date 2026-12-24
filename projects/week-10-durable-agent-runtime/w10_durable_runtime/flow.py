"""The agent as a state machine: find a part that fits a broken machine, order it, tell someone.

    look_up -> choose -> check -> order -> confirm -> notify -> end
                  ^        |
                  +--------+  the part doesn't fit, so ask the model again

A step gets the saved state and returns a new one. It never writes to the store and never calls
the supplier itself. It only says what should be sent.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .outside import Outside, Permanent
from .store import Effect, StepResult, Store

CATALOG = json.loads((Path(__file__).resolve().parent.parent / "fixtures/catalog.json").read_text())
State = dict[str, Any]


class NotYet(Exception):
    """The step is waiting for an answer from outside. This isn't an error."""


class Context:
    """What a step may read, besides its own state."""

    def __init__(self, store: Store, outside: Outside, run_id: str) -> None:
        self.recall = store.recall
        self.model = outside
        self._store, self._run_id = store, run_id

    def answer(self, kind: str) -> Any:  # noqa: ANN401
        found = self._store.outgoing(self._run_id, kind)
        if found and found[0] == "dead":
            raise Permanent(f"{kind} could not be delivered")
        if not found or found[0] != "delivered":
            raise NotYet(kind)
        return found[1]


def look_up(state: State, ctx: Context) -> StepResult:
    if state["machine"] not in CATALOG:
        raise Permanent(f"unknown machine {state['machine']}")
    if known := ctx.recall(state["machine"], "part that fits"):
        return StepResult({**state, "part": known, "from_memory": True}, "check")
    return StepResult(state, "choose")


def choose(state: State, ctx: Context) -> StepResult:
    options = CATALOG[state["machine"]]["parts"]
    part = ctx.model.choose_part(options, state.get("rejected", []))
    return StepResult({**state, "part": part}, "check")


def check(state: State, _: Context) -> StepResult:
    """Code checks the model's choice. A memory gets the same check, because it can be old."""
    entry = CATALOG[state["machine"]]
    fits = any(p["part"] == state["part"] and p["size"] == entry["needs"] for p in entry["parts"])
    if fits:
        return StepResult(state, "order")
    return StepResult({**state, "rejected": [*state.get("rejected", []), state["part"]]}, "choose")


def order(state: State, _: Context) -> StepResult:
    payload = {"part": state["part"], "for": state["machine"]}
    return StepResult(state, "confirm", [Effect("place_order", payload)])


def confirm(state: State, ctx: Context) -> StepResult:
    number = ctx.answer("place_order")["number"]
    fact = {(state["machine"], "part that fits"): state["part"]}
    return StepResult({**state, "order": number}, "notify", remember=fact)


def notify(state: State, _: Context) -> StepResult:
    text = f"Ordered {state['part']} for {state['machine']}, order {state['order']}"
    return StepResult(state, "end", [Effect("send_message", {"text": text})])


STEPS: dict[str, Callable[[State, Context], StepResult]] = {
    "look_up": look_up,
    "choose": choose,
    "check": check,
    "order": order,
    "confirm": confirm,
    "notify": notify,
}
