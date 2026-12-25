"""Typed shapes for cases and for a learner's answer. Unknown fields are rejected."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Positive = Annotated[float, Field(gt=0)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Load(Strict):
    daily_requests: Positive
    peak_factor: Annotated[float, Field(ge=1)]
    input_tokens: Positive
    output_tokens: Positive
    chunks: Annotated[float, Field(ge=0)]
    dimensions: int = 768
    log_kb: Positive
    retention_days: int


class Requirement(Strict):
    id: str
    text: str
    metric: str
    op: Literal["<=", ">="]
    limit: float


class Component(Strict):
    name: str
    serves: list[str] = Field(default_factory=list)


class Option(Strict):
    name: str
    price_in: float  # example currency units per million input tokens
    price_out: float
    fixed_monthly: float
    capacity_tps: Positive  # output tokens per second the design can produce
    token_multiplier: float = 1  # an agent reads and writes several times per request
    facts: dict[str, float]
    components: list[Component]


class System(Strict):
    id: str
    users: int
    risk: Annotated[int, Field(ge=1, le=3)]
    reversible: bool = True
    needs: list[str] = Field(default_factory=list)


class Case(Strict):
    id: str
    title: str
    situation: str
    load: Load
    requirements: list[Requirement]
    options: Annotated[list[Option], Field(min_length=2)]
    systems: list[System]
    wave_capacity: int = 2
    governance_facts: list[str]

    @model_validator(mode="after")
    def references_exist(self) -> "Case":
        known = {r.id for r in self.requirements}
        for option in self.options:
            for component in option.components:
                if unknown := set(component.serves) - known:
                    raise ValueError(f"{component.name} serves unknown requirements {unknown}")
        return self

    def option(self, name: str) -> Option | None:
        return next((o for o in self.options if o.name == name), None)


class Estimates(Strict):
    peak_qps: float
    peak_tokens_per_second: float
    index_gb: float
    log_gb: float
    monthly_cost: float


class Claim(Strict):
    requirement: str
    component: str
    because: str


class Rejection(Strict):
    option: str
    fails: str
    because: str


class Failure(Strict):
    component: str
    signal: str
    threshold: float | None = None
    fallback: str
    fallback_uses: list[str] = Field(default_factory=list)


class Trigger(Strict):
    field: Literal["daily_requests", "peak_factor", "input_tokens", "output_tokens"]
    value: float


class Governance(Strict):
    tier: int
    approver: str


class Answer(Strict):
    case: str
    summary: str
    estimates: Estimates
    chosen: str
    claims: list[Claim]
    rejected: list[Rejection]
    failures: list[Failure]
    waves: list[list[str]]
    governance: Governance
    reopen_when: Trigger


def load_cases(path: Path = FIXTURES / "cases.json") -> dict[str, Case]:
    return {c["id"]: Case.model_validate(c) for c in json.loads(path.read_text())}


def load_answer(path: Path) -> Answer:
    return Answer.model_validate_json(path.read_text())
