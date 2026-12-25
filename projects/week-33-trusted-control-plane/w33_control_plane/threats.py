"""The threat model as data, and the questions a reviewer would ask about it."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .exchange import FIXTURES

Stride = Literal[
    "spoofing",
    "tampering",
    "repudiation",
    "information disclosure",
    "denial of service",
    "elevation of privilege",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Flow(Strict):
    id: str
    source: str
    target: str
    carries: str


class Threat(Strict):
    id: str
    flow: str
    stride: Stride
    story: str
    likelihood: int = Field(ge=1, le=3)
    impact: int = Field(ge=1, le=3)
    answer: str
    attack: str | None = None  # the name of a function in attacks.py
    accepted_by: str | None = None

    @property
    def risk(self) -> int:
        return self.likelihood * self.impact

    @property
    def high(self) -> bool:
        return self.risk >= 6


class ThreatModel(Strict):
    note: str
    zones: dict[str, str]  # component to trust zone
    flows: list[Flow]
    threats: list[Threat]

    def crossings(self) -> list[Flow]:
        """Flows between zones, which is where questions pay off first."""
        return [f for f in self.flows if self.zones[f.source] != self.zones[f.target]]

    def gaps(self, attacks: set[str]) -> list[str]:
        found = []
        for flow in self.crossings():
            if not any(t.flow == flow.id for t in self.threats):
                found.append(f"{flow.id} crosses a boundary and has no threat")
        known = {f.id for f in self.flows}
        for threat in self.threats:
            if threat.flow not in known:
                found.append(f"{threat.id} names an unknown flow")
            if threat.attack and threat.attack not in attacks:
                found.append(f"{threat.id} names a missing attack")
            if threat.high and not threat.attack:
                found.append(f"{threat.id} is high risk and nothing tests it")
            if not threat.attack and not threat.accepted_by:
                found.append(f"{threat.id} has neither a test nor somebody who accepts it")
        return found


def load_model(path: Path = FIXTURES / "threats.json") -> ThreatModel:
    return ThreatModel.model_validate(json.loads(path.read_text()))
