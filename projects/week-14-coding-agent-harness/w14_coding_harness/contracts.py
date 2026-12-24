"""What passes between the agent, the harness and the evaluator."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

Stage = Literal["policy", "edit", "invariants", "checks"]
Status = Literal["ready for review", "no new idea", "out of turns"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Edit(Strict):
    """Replace one exact piece of text. It must occur once, so an outdated edit fails loudly."""

    path: str
    old: str
    new: str


class Proposal(Strict):
    edits: tuple[Edit, ...] = Field(min_length=1)
    command: tuple[str, ...] = ("check",)
    """What the agent asks to run afterwards. The harness decides whether it may."""


class Feedback(Strict):
    """Why an attempt was refused, in words the agent can act on."""

    stage: Stage
    text: str


class Attempt(Strict):
    after: Stage | None
    edits: tuple[Edit, ...]


class Task(Strict):
    id: str
    issue: str
    seed: Edit
    """Plants the bug in a healthy copy of the sample repository."""
    visible: list[tuple[str, str]]
    """Expression and expected value, shown to the agent as a failing check."""
    hidden: list[tuple[str, str]]
    """Used only by the evaluator. The loop and the agent never see these."""
    attempts: list[Attempt]
    """The scripted agent's ideas: what it tries first, and after which kind of feedback."""


class Turn(Strict):
    proposal: Proposal
    feedback: Feedback | None


class Run(Strict):
    task_id: str
    status: Status
    turns: list[Turn]
    accepted: Proposal | None


def load_tasks(path: Path = FIXTURES / "tasks.json") -> list[Task]:
    return [Task.model_validate(row) for row in json.loads(path.read_text())]
