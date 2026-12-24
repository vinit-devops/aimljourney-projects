"""Typed records shared by every module, plus fixture loading."""

import json
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

Role = Literal["organiser", "guest", "supplier", "assistant"]
Source = Literal["rules", "question", "turn", "summary", "memory"]

DECISION = re.compile(
    r"^Decision(?: \(until day (?P<until>\d+)\))?: the (?P<key>.+?) is (?P<value>.+)$"
)
FORGET = re.compile(r"^Forget: the (?P<key>.+?)\.?$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Turn(Strict):
    id: str
    tenant: str
    day: int
    role: Role
    text: str


class Task(Strict):
    id: str
    tenant: str
    kind: str
    question: str
    expected: list[str]
    """Strings the answer must contain. An empty list means the right answer is "I don't know"."""


class Restricted(Strict):
    text: str
    reason: str
    allowed_tenant: str | None
    """The only tenant whose requests may contain this text. None means no request may."""


class Item(Strict):
    """One piece of context. It never travels without saying where it came from."""

    source: Source
    ref: str
    tenant: str
    text: str

    def render(self) -> str:
        return f"[{self.source} {self.ref} tenant={self.tenant}] {self.text}"


def count_tokens(text: str) -> int:
    """Rough planning estimate: four characters per token. Real tokenizers differ."""
    return math.ceil(len(text) / 4)


def load_turns(path: Path = FIXTURES / "turns.jsonl") -> list[Turn]:
    return [Turn.model_validate_json(line) for line in path.read_text().splitlines() if line]


def load_tasks(path: Path = FIXTURES / "tasks.json") -> list[Task]:
    return [Task.model_validate(row) for row in json.loads(path.read_text())]


def load_restricted(path: Path = FIXTURES / "restricted.json") -> list[Restricted]:
    return [Restricted.model_validate(row) for row in json.loads(path.read_text())]
