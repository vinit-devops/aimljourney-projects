"""Two exercises: reviewing a pull request with seeded defects, and defending a design aloud."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .verifier import FIXTURES, read_json

Severity = Literal["high", "medium", "low"]
WEIGHT: dict[Severity, int] = {"high": 3, "medium": 2, "low": 1}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Defect(Strict):
    line: int
    kind: str
    severity: Severity
    ask: str  # A question that helps the author see it, instead of the answer.


class Finding(Strict):
    line: int
    kind: str
    why: Annotated[str, Field(min_length=15)]


class ReviewScore(BaseModel):
    found: list[Defect]
    missed: list[Defect]
    false_alarms: list[Finding]
    points: int
    possible: int
    precision: float


def score_review(findings: list[Finding], key: list[Defect]) -> ReviewScore:
    """Match by kind and line, two lines either way. Each finding can match one defect."""
    open_defects, found, false_alarms = list(key), [], []
    for finding in findings:
        near = [
            d for d in open_defects if d.kind == finding.kind and abs(d.line - finding.line) <= 2
        ]
        if near:
            best = min(near, key=lambda d: abs(d.line - finding.line))
            open_defects.remove(best)
            found.append(best)
        else:
            false_alarms.append(finding)
    earned = sum(WEIGHT[d.severity] for d in found) - len(false_alarms)
    return ReviewScore(
        found=found, missed=open_defects, false_alarms=false_alarms, points=max(0, earned),
        possible=sum(WEIGHT[d.severity] for d in key),
        precision=len(found) / len(findings) if findings else 0.0,
    )  # fmt: skip


def answer_key() -> list[Defect]:
    return [Defect.model_validate(d) for d in read_json("review/key.json")]


def load_findings(path: Path) -> list[Finding]:
    return [Finding.model_validate(f) for f in json.loads(path.read_text())]


def numbered_patch() -> str:
    lines = (FIXTURES / "review/refund_worker.py.txt").read_text().splitlines()
    return "\n".join(f"{n:3} {line}".rstrip() for n, line in enumerate(lines, 1))


class Stage(Strict):
    name: str
    minutes: int


class Criterion(Strict):
    name: str
    weak: str
    strong: str


class DesignCase(Strict):
    id: str
    prompt: str
    twist: str
    stages: list[Stage]
    rubric: list[Criterion]


class Mark(Strict):
    points: Annotated[int, Field(ge=0, le=4)]
    quote: str


class Rehearsal(Strict):
    case: str
    minutes: dict[str, int]
    answer: str
    marks: dict[str, Mark]


def design_cases() -> dict[str, DesignCase]:
    return {c["id"]: DesignCase.model_validate(c) for c in read_json("design_cases.json")}


def score_rehearsal(rehearsal: Rehearsal, case: DesignCase) -> tuple[int, list[str]]:
    """Add up the marks, but only those whose quote really occurs in the answer."""
    notes: list[str] = []
    total = 0
    spoken = " ".join(rehearsal.answer.lower().split())
    for criterion in case.rubric:
        mark = rehearsal.marks.get(criterion.name)
        if mark is None:
            notes.append(f"{criterion.name}: not marked")
        elif mark.points and (
            len(mark.quote.split()) < 4 or " ".join(mark.quote.lower().split()) not in spoken
        ):
            notes.append(f"{criterion.name}: {mark.points} points withdrawn, quote not in answer")
        else:
            total += mark.points
    for stage in case.stages:
        used = rehearsal.minutes.get(stage.name, 0)
        if used == 0:
            notes.append(f"{stage.name}: skipped")
        elif used > stage.minutes * 1.5:
            notes.append(f"{stage.name}: {used} minutes, planned {stage.minutes}")
    return total, notes
