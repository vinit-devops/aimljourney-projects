"""Tasks, the scripted agent's attempts and the limits of the repair loop."""

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "features.toml"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Attempt(Contract):
    note: str
    files: Annotated[dict[str, str], Field(min_length=1)]


class Feature(Contract):
    id: Annotated[str, Field(pattern=r"^[a-z-]+$")]
    title: str
    check: str
    canary: str = ""
    attempts: Annotated[list[Attempt], Field(min_length=1)]

    @property
    def check_path(self) -> str:
        return f"checks/check_{self.id.replace('-', '_')}.py"


class Backlog(Contract):
    base: dict[str, str]
    features: list[Feature]


class Limits(Contract):
    """When to stop repairing. `patience` counts identical failures in a row."""

    max_attempts: Annotated[int, Field(ge=1)] = 4
    patience: Annotated[int, Field(ge=2)] = 2


def load_backlog(path: Path = FIXTURE) -> Backlog:
    return Backlog.model_validate(tomllib.loads(path.read_text()))


def inputs_digest(backlog: Backlog, limits: Limits) -> str:
    body = {"backlog": backlog.model_dump(), "limits": limits.model_dump()}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def propose(feature: Feature, attempt: int) -> Attempt | None:
    """The scripted agent. It returns prewritten patches in order and reads no feedback.

    A real agent would receive the last failure and write new code here. Nothing else changes.
    """
    return feature.attempts[attempt - 1] if attempt <= len(feature.attempts) else None
