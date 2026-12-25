"""Turn interview notes into a ranked list of use cases, and mark every number nobody backed."""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def read_json(name: str) -> Any:  # noqa: ANN401
    return json.loads((FIXTURES / name).read_text())


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Note(Strict):
    id: str
    who: str
    text: str
    measured: bool  # Counted from a system, or somebody's impression?


class UseCase(Strict):
    name: str
    monthly_volume: int
    minutes_each: float
    share_helped: float
    effort_weeks: float
    owner: str | None
    if_wrong: Literal["noticed before sending", "customer sees it", "can't be undone"]
    based_on: list[str]


class Score(BaseModel):
    name: str
    hours_a_month: float
    per_week_of_effort: float
    excluded: list[str]
    guesses: list[str]


def score(case: UseCase, notes: dict[str, Note]) -> Score:
    """Exclusions come first. A big number can't rescue a case that nobody owns."""
    missing = [n for n in case.based_on if n not in notes]
    if missing:
        raise ValueError(f"{case.name} cites unknown notes: {', '.join(missing)}")
    excluded = []
    if case.owner is None:
        excluded.append("no owner")
    if case.if_wrong == "can't be undone":
        excluded.append("mistakes can't be undone")
    hours = case.monthly_volume * case.minutes_each * case.share_helped / 60
    return Score(
        name=case.name, hours_a_month=round(hours, 1),
        per_week_of_effort=round(hours / case.effort_weeks, 1), excluded=excluded,
        guesses=[n for n in case.based_on if not notes[n].measured],
    )  # fmt: skip


def rank(cases: list[UseCase], notes: dict[str, Note]) -> list[Score]:
    scores = [score(c, notes) for c in cases]
    return sorted(scores, key=lambda s: (bool(s.excluded), -s.per_week_of_effort, s.name))


def discover() -> list[Score]:
    notes = {n["id"]: Note.model_validate(n) for n in read_json("notes.json")}
    return rank([UseCase.model_validate(c) for c in read_json("use_cases.json")], notes)
