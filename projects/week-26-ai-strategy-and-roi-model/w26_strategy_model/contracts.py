"""The portfolio, the risk register and measured outcomes as typed data.

Money is in thousands of an example currency. Months are relative: month 1 is the first one.
"""

import json
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Share = Annotated[float, Field(ge=0, le=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Range(Strict):
    low: Annotated[float, Field(ge=0)]
    likely: float
    high: float

    @model_validator(mode="after")
    def ordered(self) -> "Range":
        if not self.low <= self.likely <= self.high:
            raise ValueError("a range must satisfy low <= likely <= high")
        return self


class Runbook(Strict):
    alert: str
    first_action: str


class Initiative(Strict):
    id: str
    name: str
    build_owner: str
    run_owner: str
    build_people: Annotated[int, Field(ge=1)]
    build_months: Annotated[int, Field(ge=1)]
    run_people: Annotated[int, Field(ge=0)] = 0
    run_cost: float  # each month once live
    value: Range  # each month if everybody meant to use it did
    adoption: Range  # share of those people who end up using it
    months_to_half: Range  # months after launch until half of that adoption is reached
    needs: list[str] = Field(default_factory=list)
    runbook: Runbook | None = None


class Control(Strict):
    name: str
    owner: str
    keeps: Share  # share of the events that still happen with the control in place
    cost: float
    in_place: bool = False


class Risk(Strict):
    id: str
    initiative: str
    event: str
    per_year: Range
    damage: Range
    controls: list[Control] = Field(default_factory=list)


class Appetite(Strict):
    expected_loss: float  # per risk and year
    severe_damage: float  # one event this large counts as severe
    severe_chance: Share  # accepted chance per year of at least one severe event


class Portfolio(Strict):
    company: str
    diagnosis: str
    capacity: int
    person_month: float
    roadmap_months: int = 12
    value_months: int = 24  # value and cost are counted up to this month
    start_floor: Share = 0.5  # don't start below this chance of a positive result
    stop_floor: Share = 0.4  # stop below this chance that carrying on pays
    appetite: Appetite
    initiatives: list[Initiative]
    risks: list[Risk]

    @model_validator(mode="after")
    def references_exist(self) -> "Portfolio":
        ids = [i.id for i in self.initiatives]
        if len(ids) != len(set(ids)):
            raise ValueError("initiative ids must be unique")
        used = {n for i in self.initiatives for n in i.needs} | {r.initiative for r in self.risks}
        if unknown := used - set(ids):
            raise ValueError(f"unknown initiatives: {', '.join(sorted(unknown))}")
        return self

    def initiative(self, name: str) -> Initiative:
        return next(i for i in self.initiatives if i.id == name)


class Measurement(Strict):
    initiative: str
    months_live: Annotated[int, Field(ge=1)]
    adoption: Share
    value_at_full: float | None = None  # measured value, scaled to everybody using it
    source: str


def load_portfolio(path: Path = FIXTURES / "portfolio.json") -> Portfolio:
    return Portfolio.model_validate_json(path.read_text())


def load_evidence(path: Path = FIXTURES / "evidence.json") -> list[Measurement]:
    return [Measurement.model_validate(m) for m in json.loads(path.read_text())]
