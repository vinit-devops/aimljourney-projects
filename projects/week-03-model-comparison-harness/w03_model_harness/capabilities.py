"""What each provider claims to support, and what a probe actually observes."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from .contracts import FIXTURES, Provider, Request
from .runner import find_problems

NEEDS = ("tool_calls", "strict_schema", "streaming", "eu_region")


@dataclass(frozen=True)
class Claim:
    value: bool | None  # None means nobody has written it down.
    source: str


def load_claims() -> dict[str, dict[str, Claim]]:
    raw = json.loads((FIXTURES / "capabilities.json").read_text(encoding="utf-8"))
    return {
        name: {need: Claim(c["value"], c["source"]) for need, c in cells.items()}
        for name, cells in raw.items()
    }


def gaps(claims: dict[str, Claim], needs: Sequence[str]) -> list[str]:
    """Unknown counts as no: the fix is to go and check, not to assume."""
    problems: list[str] = []
    for need in needs:
        claim = claims.get(need, Claim(None, "missing from the matrix"))
        if claim.value is None:
            problems.append(f"{need} unverified ({claim.source})")
        elif not claim.value:
            problems.append(f"{need} not supported")
    return problems


PROBES = (
    "I was charged twice today.",
    "Do you offer guided tours?",
    "My order is late.",
)


async def probe_schema(provider: Provider) -> list[str]:
    """Ask questions that tempt a model to leave the schema and return what broke it."""
    broken: list[str] = []
    for i, text in enumerate(PROBES):
        reply = await provider.complete(Request(request_id=f"probe-{i}", text=text))
        broken += find_problems(reply.json_text, text)[1]
    return broken
