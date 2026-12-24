"""Shared types. Tenant, user and agent ids come from sign-in, never from a prompt."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Label = Literal["public", "internal", "restricted"]


class AccessDenied(Exception):
    """The caller may not do this. The message never says whether the resource exists."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Agent(Strict):
    actions: list[str]
    labels: list[Label]


class Document(Strict):
    id: str
    title: str
    label: Label
    allow: list[str]
    deny: list[str] = []
    text: str


class Tenant(Strict):
    enabled_agents: list[str]
    agent_labels: list[Label]
    users: dict[str, list[str]]  # user -> actions
    groups: dict[str, list[str]]  # group -> members, which may be other groups
    documents: list[Document]


class World(Strict):
    agents: dict[str, Agent]
    tenants: dict[str, Tenant]


def load_world(path: Path = FIXTURES / "world.json") -> World:
    return World.model_validate_json(path.read_text())


@dataclass(frozen=True)
class Caller:
    tenant: str
    user: str
    agent: str


@dataclass(frozen=True)
class Authority:
    """What this user, through this agent, inside this tenant, may do at this moment."""

    caller: Caller
    actions: frozenset[str]
    labels: frozenset[str]
    principals: frozenset[str]

    @property
    def fingerprint(self) -> str:
        """Changes when any right changes, so a cached answer cannot outlive a permission."""
        c = self.caller
        parts = [c.tenant, c.user, c.agent, *map(sorted, (self.actions, self.labels))]
        parts.append(sorted(self.principals))
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Hit:
    """One retrieved passage with enough provenance to check it against the source."""

    tenant: str
    doc_id: str
    version: int
    title: str
    label: str
    start: int
    end: int
    sha256: str
    text: str
    score: float

    @property
    def citation(self) -> str:
        return f"{self.doc_id}@v{self.version}[{self.start}:{self.end}]"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
