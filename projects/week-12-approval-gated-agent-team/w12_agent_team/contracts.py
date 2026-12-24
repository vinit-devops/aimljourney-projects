"""Typed handoffs between agents, and the fixture records.

A handoff is the only thing one agent receives from another. `extra="forbid"` means nobody can
slip a transcript or a private note into it without changing this file.
"""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "repairs.json"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Contractor(Strict):
    contractor_id: str
    name: str
    trade: str
    quote_cents: int = Field(gt=0)


class Ticket(Strict):
    ticket_id: str
    summary: str
    private_note: str
    """For whoever visits the flat. Planning and execution have no reason to see it."""


class Review(Strict):
    approve: bool
    reason: str
    minutes: int
    """How long the scripted reviewer takes to answer."""


class Expected(Strict):
    contractor_id: str | None
    earliest_day: int


class Fixture(Strict):
    contractors: list[Contractor]
    tickets: list[Ticket]
    reviews: dict[str, Review]
    expected: dict[str, Expected]


class Action(Strict):
    """One exact tool call. This is what a human approves, down to the last cent."""

    tool: str
    arguments: dict[str, str | int]


class ResearchBrief(Strict):
    ticket_id: str


class Findings(Strict):
    ticket_id: str
    summary: str
    trade: str | None
    options: list[Contractor]


class Proposal(Strict):
    ticket_id: str
    action: Action | None
    rationale: str


class ExecutionOrder(Strict):
    action: Action
    approval_id: str


class Receipt(Strict):
    ok: bool
    detail: str


def load_fixture(path: Path = FIXTURE) -> Fixture:
    return Fixture.model_validate(json.loads(path.read_text()))
