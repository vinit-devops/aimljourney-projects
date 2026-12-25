"""Operator commands, and a drill in which somebody follows the runbook to the letter.

The state lives in a file, so each command stands alone, as it would in a terminal at night.
"""

import asyncio
import json
import shlex
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from .customer import CustomerClient, CustomerSystem, Order
from .discovery import Strict, read_json
from .tools import ToolClient, ToolError, ToolServer

HEALTHY = {"key": "read-key", "vault": "read-key", "stopped": False, "today": 30, "loaded": 30}
FAULTS: dict[str, dict[str, Any]] = {
    "key was changed": {"vault": "read-key-2", "loaded": 27},
    "orders are old": {"loaded": 21},
    "left stopped": {"stopped": True},
}


class Entry(Strict):
    symptom: str
    commands: list[str]


class DrillResult(BaseModel):
    fault: str
    solved: bool
    transcript: list[str]


class Operations:
    """The five commands that the customer's team gets."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "state.json"
        self.orders_path = folder / "orders.json"

    def state(self) -> dict[str, Any]:
        return json.loads(self.path.read_text())

    def update(self, **changes: object) -> None:
        self.path.write_text(json.dumps(self.state() | changes))

    def execute(self, line: str) -> str:
        name, *arguments = shlex.split(line)
        commands = {
            "status": self.status, "use-vault-key": self.use_vault_key,
            "reload-orders": self.reload, "resume": self.resume, "smoke": self.smoke,
        }  # fmt: skip
        if name not in commands or arguments:
            return f"unknown command: {line}"
        return commands[name]()

    def system(self) -> CustomerSystem:
        return CustomerSystem({self.state()["vault"]: {"read"}})  # Only the newest key works.

    def status(self) -> str:
        state = self.state()
        if state["stopped"]:
            return "assistant: stopped"
        try:
            asyncio.run(CustomerClient(self.system(), state["key"]).get(1))
        except httpx.HTTPStatusError as exc:
            return f"customer system: refused with {exc.response.status_code}"
        age = state["today"] - state["loaded"]
        return "all good" if age <= 1 else f"orders: {age} days old"

    def use_vault_key(self) -> str:
        self.update(key=self.state()["vault"])
        return "key replaced"

    def reload(self) -> str:
        try:
            data = asyncio.run(CustomerClient(self.system(), self.state()["key"]).load())
        except httpx.HTTPStatusError as exc:
            return f"failed: refused with {exc.response.status_code}"
        self.orders_path.write_text(
            json.dumps({k: o.model_dump(mode="json") for k, o in data.orders.items()})
        )
        self.update(loaded=self.state()["today"])
        return f"{len(data.orders)} orders loaded"

    def resume(self) -> str:
        self.update(stopped=False)
        return "assistant: running"

    def smoke(self) -> str:
        """One real question through the tool server. Fresh data counts, not only an answer."""
        state = self.state()
        if state["today"] - state["loaded"] > 1:
            return "smoke failed: orders are old"
        orders = {k: Order.model_validate(o) for k, o in json.loads(self.orders_path.read_text()).items()}  # fmt: skip # noqa: E501
        server = ToolServer(orders)
        server.stopped = state["stopped"]
        try:
            order = asyncio.run(ToolClient(server).order("A-1001", "C-01"))
        except ToolError as exc:
            return f"smoke failed: {exc}"
        return f"smoke ok: {order.id} is {order.status}"


def load_runbook(version: int) -> list[Entry]:
    return [Entry.model_validate(e) for e in read_json(f"runbook-{version}.json")]


def drill(fault: str, runbook: list[Entry], folder: Path) -> DrillResult:
    """Break something, then act like an operator who knows nothing beyond the runbook."""
    ops = Operations(folder)
    ops.path.write_text(json.dumps(HEALTHY))
    ops.reload()
    ops.update(**FAULTS[fault])
    seen = ops.execute("status")
    transcript = [f"status: {seen}"]
    entry = next((e for e in runbook if seen.startswith(e.symptom)), None)
    if entry is None:
        transcript.append("the runbook has nothing on this")
        return DrillResult(fault=fault, solved=False, transcript=transcript)
    transcript += [f"{line}: {ops.execute(line)}" for line in entry.commands]
    final = ops.execute("smoke")  # The observer checks, not the operator.
    transcript.append(f"observer's check: {final}")
    return DrillResult(fault=fault, solved=final.startswith("smoke ok"), transcript=transcript)
