"""A claim-level groundedness grader: is each claim supported by the retrieved passages?

It compares words and numbers, not meaning. That makes it cheap, repeatable and wrong in ways
you can name. `claims.json` holds human labels that show where.
"""

import json
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .dataset import FIXTURES
from .retrieve import sentences, words

THRESHOLD = 0.6


class LabelledClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    trap: str
    claim: str
    evidence: list[str]
    human: bool


def support(claim: str, passages: Iterable[str]) -> float:
    """Best share of the claim's words found in one evidence sentence.

    Every number in the claim must appear in that sentence, or the sentence scores 0.
    """
    wanted = set(words(claim))
    if not wanted:
        return 0.0
    numbers = {w for w in wanted if w[0].isdigit()}
    best = 0.0
    for sentence in (s for p in passages for s in sentences(p)):
        found = set(words(sentence))
        if numbers <= found:
            best = max(best, len(wanted & found) / len(wanted))
    return best


def supported(claim: str, passages: Iterable[str], threshold: float = THRESHOLD) -> bool:
    return support(claim, passages) >= threshold


def load_claims(path: Path = FIXTURES / "claims.json") -> list[LabelledClaim]:
    return [LabelledClaim.model_validate(c) for c in json.loads(path.read_text())]
