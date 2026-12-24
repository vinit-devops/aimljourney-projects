"""Generate 312 invented policy documents for three tenants, with questions about them."""

import json
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).parent.parent / "fixtures"
DATA = json.loads((FIXTURES / "topics.json").read_text(encoding="utf-8"))
TENANTS: Sequence[str] = DATA["tenants"]
Name = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")]


class DocumentIn(BaseModel):
    """What the service accepts. It is checked before the database sees anything."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tenant: Name
    source_id: Name
    title: Annotated[str, Field(min_length=1, max_length=200)]
    department: Literal["people", "finance", "security", "facilities"]
    year: Annotated[int, Field(ge=2000, le=2100)]
    text: Annotated[str, Field(min_length=20, max_length=50_000)]


@dataclass(frozen=True)
class Question:
    text: str
    tenant: str
    source_id: str
    answer: str  # Exact words that a useful chunk must contain.


def _number(*parts: str) -> int:
    """A stable value from 2 to 21, so every tenant and site has its own rule."""
    return 2 + zlib.crc32("/".join(parts).encode()) % 20


def make_document(tenant: str, topic: dict[str, str], site: str) -> DocumentIn:
    n = _number(tenant, topic["id"], site)
    text = (
        f"# {topic['title']} in {site}\n"
        f"This page is for everyone who works in {site}. It replaces all earlier versions.\n"
        f"## The rule\n{topic['rule'].format(n=n)} The {site} office reviews this every year.\n"
        f"## What to do\n{topic['process']} Ask the {site} help desk if you get stuck.\n"
        f"## Good to know\n{topic['detail']}\n"
    )
    return DocumentIn(
        tenant=tenant,
        source_id=f"{topic['id']}-{site.lower()}",
        title=f"{topic['title']} in {site}",
        department=topic["department"],  # pyright: ignore[reportArgumentType]
        year=2020 + n % 6,
        text=text,
    )


def make_corpus() -> list[DocumentIn]:
    return [make_document(t, x, s) for t in TENANTS for x in DATA["topics"] for s in DATA["sites"]]


def make_questions(wording: Literal["question", "paraphrase"]) -> list[Question]:
    """One question per topic and tenant. A paraphrase shares few words with its document."""
    out: list[Question] = []
    for t, tenant in enumerate(TENANTS):
        for i, topic in enumerate(DATA["topics"]):
            site = DATA["sites"][(5 * i + 3 * t) % len(DATA["sites"])]
            n = _number(tenant, topic["id"], site)
            source_id = f"{topic['id']}-{site.lower()}"
            text, answer = topic[wording].format(site=site), topic["answer"].format(n=n)
            out.append(Question(text, tenant, source_id, answer))
    return out
