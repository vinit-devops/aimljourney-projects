"""An RFC as typed data. Gaps are allowed here on purpose, because finding them is lint.py's job."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Op = Literal["<=", ">="]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Constraint(Strict):
    id: str
    text: str


class Persona(Strict):
    id: str
    name: str
    situation: str
    constraints: list[Constraint] = Field(default_factory=list)


class Metric(Strict):
    """A service level indicator (SLI): a number with an exact definition."""

    id: str
    definition: str
    unit: Literal["share", "count", "seconds"]
    measured_by: str = ""  # where the number comes from


class Requirement(Strict):
    id: str
    text: str
    serves: list[str] = Field(default_factory=list)  # persona constraints or risks
    metric: str | None = None
    op: Op | None = None
    target: float | None = None
    sample: int | None = None  # how many cases the number is based on


class Alternative(Strict):
    name: str
    summary: str
    estimates: dict[str, float] = Field(default_factory=dict)  # by metric
    fails: str | None = None  # the requirement that rules it out


class Risk(Strict):
    id: str
    event: str
    owner: str | None = None
    response: str | None = None
    signal: str | None = None  # the metric that shows it happening


class Acceptance(Strict):
    id: str
    requirement: str
    metric: str
    op: Op
    target: float


class Node(Strict):
    """The goal is the product of its children, and so on down the tree."""

    name: str
    baseline: float
    children: list["Node"] = Field(default_factory=list)


class Guardrail(Strict):
    metric: str
    because: str


class Rfc(Strict):
    title: str
    problem: str
    personas: list[Persona]
    metrics: list[Metric] = Field(default_factory=list)
    parts_of_one: list[list[str]] = Field(default_factory=list)  # shares that add up to 1
    requirements: list[Requirement]
    chosen: str
    alternatives: list[Alternative]
    risks: list[Risk]
    acceptance: list[Acceptance]
    goal: Node
    guardrails: list[Guardrail] = Field(default_factory=list)
    way_back: str = ""

    @model_validator(mode="after")
    def ids_are_unique(self) -> "Rfc":
        ids = [r.id for r in self.requirements] + [r.id for r in self.risks]
        ids += [c.id for p in self.personas for c in p.constraints]
        ids += [a.id for a in self.acceptance]
        if twice := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"ids used twice: {', '.join(twice)}")
        return self


def load_rfc(path: Path) -> Rfc:
    return Rfc.model_validate_json(path.read_text())
