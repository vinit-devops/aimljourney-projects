"""The types every provider must be translated into, and the contract model output must meet."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

FIXTURES = Path(__file__).parent.parent / "fixtures"


class Triage(BaseModel):
    """What the support system stores. Anything else is rejected, however sensible it looks."""

    model_config = ConfigDict(extra="forbid")
    category: Literal["delivery", "billing", "account", "damage", "other"]
    priority: Literal["low", "normal", "high"]
    order_id: Annotated[str, Field(pattern=r"^PW\d{4}$")] | None


class Ticket(BaseModel):
    id: str
    slice: Literal["plain", "tricky"]
    text: str
    expected: Triage


class Request(BaseModel):
    """One question for one model. `problems` is filled in only when asking for a repair."""

    request_id: str
    text: str
    problems: list[str] = []
    attempt: int = 0


class Reply(BaseModel):
    """A provider-neutral reply: the JSON text the model wrote, whatever envelope it came in."""

    json_text: str
    input_tokens: int
    output_tokens: int
    seconds: float


class Provider(Protocol):
    """Structural typing: an adapter needs these members and no shared base class."""

    @property
    def name(self) -> str: ...

    async def complete(self, request: Request) -> Reply: ...

    def stream(self, request: Request) -> AsyncIterator[str]:
        """Yield only new text. Joined together it equals `complete(...).json_text`."""
        ...


def load_tickets() -> list[Ticket]:
    data = json.loads((FIXTURES / "tickets.json").read_text(encoding="utf-8"))
    return TypeAdapter(list[Ticket]).validate_python(data)
