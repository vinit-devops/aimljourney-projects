"""Typed inputs and outputs. Everything that crosses a boundary is validated here."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Need = Literal["general", "policy", "account", "multi_step"]
PatternName = Literal["direct", "rag", "agent"]
Rate = Annotated[float, Field(ge=0, le=1)]
Positive = Annotated[float, Field(gt=0)]

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class Contract(BaseModel):
    """Reject unknown fields, so a misspelled constraint fails instead of being ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Constraints(Contract):
    min_success_rate: Rate
    min_weakest_need_rate: Rate
    min_grounded_rate: Rate
    max_median_seconds: Positive
    max_p95_seconds: Positive
    max_cost_per_question_usd: Positive
    max_monthly_cost_usd: Positive
    max_components: Annotated[int, Field(ge=1)]


class Brief(Contract):
    product: Annotated[str, Field(min_length=3)]
    business_goal: Annotated[str, Field(min_length=10)]
    monthly_questions: Annotated[int, Field(gt=0)]
    constraints: Constraints


class Question(Contract):
    id: str
    need: Need
    text: Annotated[str, Field(min_length=5)]


class Assumptions(Contract):
    note: str
    input_usd_per_million_tokens: Positive
    output_usd_per_million_tokens: Positive
    first_token_seconds: Positive
    output_tokens_per_second: Positive
    latency_spread: Annotated[float, Field(ge=0, lt=1)]
    retrieval_seconds: Positive
    tool_seconds: Positive
    success_by_need: dict[PatternName, dict[Need, Rate]]


class Measurement(Contract):
    """What one pattern scored over the whole question set."""

    pattern: PatternName
    success_rate: Rate
    success_by_need: dict[Need, Rate]
    weakest_need_rate: Rate
    grounded_rate: Rate
    median_seconds: Positive
    p95_seconds: Positive
    cost_per_question_usd: Positive
    monthly_cost_usd: Positive
    components: int


class RequirementResult(Contract):
    requirement: str
    target: str
    actual: str
    passed: bool


class Evaluation(Contract):
    measurement: Measurement
    requirements: list[RequirementResult]

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.requirements)


class Decision(Contract):
    """Version 1 of the report other tools may read. Add optional fields; never rename."""

    schema_version: Literal[1] = 1
    product: str
    chosen: PatternName | None
    reason: str
    evaluations: list[Evaluation]


def load_brief(path: Path = FIXTURES / "brief.json") -> Brief:
    return Brief.model_validate_json(path.read_text())


def load_assumptions(path: Path = FIXTURES / "assumptions.json") -> Assumptions:
    return Assumptions.model_validate_json(path.read_text())


def load_questions(path: Path = FIXTURES / "questions.json") -> list[Question]:
    return TypeAdapter(list[Question]).validate_json(path.read_text())
