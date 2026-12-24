"""Policy, sessions and tool arguments. Unknown arguments are refused, not ignored."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

POLICY = Path(__file__).resolve().parent.parent / "fixtures" / "policy.json"


class Denied(Exception):
    """A control refused the call. `control` names which one."""

    def __init__(self, control: str, reason: str) -> None:
        super().__init__(reason)
        self.control = control


class ToolError(Exception):
    """The call was allowed and failed for an ordinary reason, such as a missing file."""


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HostRule(Contract):
    name: str
    credential: bool = False  # the broker attaches a token for this host


class Policy(Contract):
    hosts: list[HostRule]
    max_file_bytes: Annotated[int, Field(gt=0)]
    max_output_bytes: Annotated[int, Field(gt=0)]
    max_seconds: Annotated[float, Field(gt=0)]
    max_redirects: Annotated[int, Field(ge=0)]
    token_seconds: Annotated[int, Field(gt=0)]
    untrusted_folders: list[str]
    public_folders: list[str]

    def host(self, name: str) -> HostRule | None:
        return next((h for h in self.hosts if h.name == name), None)


class Read(Contract):
    path: str


class Write(Contract):
    path: str
    text: str


class Fetch(Contract):
    url: str


class Post(Contract):
    url: str
    body: str


class RunCommand(Contract):
    command: str
    path: str


@dataclass
class Session:
    """Who is acting, for whom, and what the agent has seen so far.

    The tenant comes from the signed-in user. It's never a tool argument, because the model
    writes those.
    """

    id: str
    tenant: str
    user: str
    scopes: frozenset[str] = frozenset({"read", "write"})
    untrusted: list[str] = field(default_factory=list)
    private: list[str] = field(default_factory=list)


def load_policy(path: Path = POLICY) -> Policy:
    return Policy.model_validate_json(path.read_text())
