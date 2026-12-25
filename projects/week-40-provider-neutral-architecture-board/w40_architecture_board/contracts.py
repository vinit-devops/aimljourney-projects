"""What a team brings to a hearing. Unknown fields are refused, so typos can't hide a claim."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Kind = Literal["measured", "calculated", "contract", "rehearsal", "statement"]
Count = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(gt=0)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Control(Strict):
    id: str
    promise: str
    limit: float  # Every control here is "at most this much".
    unit: str
    accepts: list[Kind]
    max_age_days: int
    can_be_condition: bool  # May this be delivered after a "yes, if"?


class Evidence(Strict):
    id: str
    option: str
    control: str
    kind: Kind
    value: float
    made_on: date
    note: str = ""


class Claim(Strict):
    control: str
    value: float
    evidence: str | None = None


class Design(Strict):
    regions: Literal[1, 2]
    replication_minutes: Count
    backup_every_minutes: Positive
    restore_minutes: Count
    model_routes: Literal[1, 2]
    second_route_share: Annotated[float, Field(ge=0, le=1)]  # Of normal traffic, by contract.
    probe_every_minutes: Positive
    failures_to_switch: Positive
    switch_minutes: Count
    skipped_login_checks: list[Literal["state", "nonce", "audience", "expiry"]] = []


class Prices(Strict):
    """Example numbers in cents. They are not any provider's prices."""

    input_per_million: Count
    output_per_million: Count
    fixed_monthly: Count
    server_monthly: Count = 0
    requests_per_server: Positive = 1
    staff_hours: Count


class Option(Strict):
    name: str
    idea: str
    design: Design
    prices: Prices
    claims: list[Claim]


class Owner(Strict):
    subject: str
    accountable: list[str]
    until: date | None = None


class Hearing(Strict):
    title: str
    held_on: date
    monthly_requests: dict[Literal["low", "base", "high"], Positive]
    input_tokens: Positive
    output_tokens: Positive
    hourly_rate: Positive
    controls: list[Control]
    options: list[Option]
    documents: list[Evidence]
    people: list[str]
    external: list[str]
    owners: list[Owner]

    @model_validator(mode="after")
    def known_controls(self) -> "Hearing":
        ids = {c.id for c in self.controls}
        for option in self.options:
            claimed = [c.control for c in option.claims]
            if set(claimed) - ids or len(claimed) != len(set(claimed)):
                raise ValueError(f"{option.name}: unknown or repeated control in claims")
        return self

    def option(self, name: str) -> Option:
        return next(o for o in self.options if o.name == name)


def load_hearing(number: int, folder: Path = FIXTURES) -> Hearing:
    return Hearing.model_validate_json((folder / f"hearing-{number}.json").read_text())
