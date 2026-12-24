"""Shared types. Money is always whole cents, so arithmetic checks are exact."""

from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Gray = NDArray[np.float64]
Layout = Literal["rows", "columns"]
Condition = Literal[
    "clean",
    "scan",
    "rotated",
    "noisy",
    "smudged",
    "unmapped_font",
    "swapped_digits",
    "tampered_total",
    "tampered_everything",
    "hidden_text",
]
RouteName = Literal["text", "vision", "both"]
FIELDS = ("vendor", "number", "date", "subtotal", "tax", "total")
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Case(Contract):
    """A recipe for one synthetic document. `level` is degrees, noise share or unused."""

    id: str
    layout: Layout
    condition: Condition
    seed: int
    large: bool = False
    level: float = 0.0


class Box(Contract):
    """Position in character cells: left, top, right (exclusive), bottom (exclusive)."""

    left: int
    top: int
    right: int
    bottom: int


class FieldValue(Contract):
    value: str
    confidence: Annotated[float, Field(ge=0, le=1)]
    source: Literal["text", "vision"]
    box: Box | None = None


class LineItem(Contract):
    description: str
    quantity: int
    unit_cents: int
    amount_cents: int


class Reading(Contract):
    """What one route believes the document says. Missing fields are absent, never guessed."""

    fields: dict[str, FieldValue]
    lines: list[LineItem]
    unread_rows: int = 0


class Extraction(Contract):
    """Version 1 of the plugin's answer."""

    schema_version: Literal[1] = 1
    document_id: str
    route: RouteName
    route_reason: str
    reading: Reading
    problems: list[str]
    needs_review: bool
    input_tokens: int


def load_cases(path: Path = FIXTURES / "cases.json") -> list[Case]:
    return TypeAdapter(list[Case]).validate_json(path.read_text())


def cents(text: str) -> int | None:
    """Parse `1234.50` strictly. `12O.00` with a letter O is an error, not 120."""
    whole, dot, part = text.partition(".")
    if dot and whole and len(part) == 2 and (whole + part).isascii() and (whole + part).isdigit():
        return int(whole) * 100 + int(part)
    return None


def money(value: int) -> str:
    return f"{value // 100}.{value % 100:02d}"
