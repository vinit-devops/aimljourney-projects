"""Name the first consequential failure in a recorded run. The recordings are invented."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .skills import ROOT

Failure = Literal[
    "none",
    "wrong skill",
    "skill not used",
    "instructions skipped",
    "error hidden",
    "question left open",
    "remote failure",
    "wrong content",
]
FIXES: dict[str, str] = {
    "wrong skill": "sharpen the description, add this request to the selection test",
    "skill not used": "add the user's words to the description",
    "instructions skipped": "move the step up, or make a script do it",
    "error hidden": "block success claims after a failed script",
    "question left open": "treat input-required as unfinished work",
    "remote failure": "retry if safe, then tell the user",
    "wrong content": "read the run: the process looks fine, the result isn't",
}


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["select", "load", "script", "remote", "answer"]
    name: str = ""
    ok: bool = True
    state: str = ""
    claims_success: bool = False


class Trajectory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    wanted: str | None
    correct: bool
    """Judged from the outcome by a person, never from the agent's own claim."""
    label: Failure
    """The label a person gave after reading the whole run."""
    steps: list[Step]


def classify(run: Trajectory) -> Failure:
    """Check causes in the order they happen, because an early mistake explains later ones."""
    if run.correct:
        return "none"
    selected = next((s.name for s in run.steps if s.kind == "select"), None)
    remote = [s for s in run.steps if s.kind == "remote"]
    if selected and selected != run.wanted:
        return "wrong skill"
    if run.wanted and not selected and not remote:
        return "skill not used"
    if remote and remote[-1].state == "TASK_STATE_INPUT_REQUIRED":
        return "question left open"
    if remote and remote[-1].state != "TASK_STATE_COMPLETED":
        return "remote failure"
    scripts = [s for s in run.steps if s.kind == "script"]
    if selected and not scripts:
        return "instructions skipped"
    if scripts and not scripts[-1].ok and run.steps[-1].claims_success:
        return "error hidden"
    return "wrong content"


def load_runs(path: Path = ROOT / "fixtures/trajectories.json") -> list[Trajectory]:
    return [Trajectory.model_validate(row) for row in json.loads(path.read_text())]


def disagreements(runs: Sequence[Trajectory]) -> list[tuple[Trajectory, Failure]]:
    return [(run, found) for run in runs if (found := classify(run)) != run.label]
