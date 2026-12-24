"""Choose a skill from its label, and test that choice like a classifier.

The selector counts shared words. It stands in for a model, and it makes the same kinds of
mistakes: it misses unusual wording and is drawn to familiar words in the wrong request.
"""

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from .skills import ROOT

STOP = frozenset(
    "a an and any are asks before between can do does for from have in into is it its last list my "
    "of on or some someone that the there these this to turn use we what when whether which who "
    "why with you".split()
)
VAGUE = {
    "changelog-notes": "Helps with release and version work.",
    "csv-health-check": "Helps with data files.",
}


class Request(NamedTuple):
    text: str
    expected: str | None


class Score(NamedTuple):
    skill: str
    precision: float | None
    """Of the requests that opened this skill, how many should have. None if it never opened."""
    recall: float
    """Of the requests that needed it, how many opened it."""


def words(text: str) -> set[str]:
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in found} - STOP


def select(request: str, labels: Mapping[str, str], threshold: int = 2) -> str | None:
    wanted = words(request)
    scores = {name: len(wanted & words(name + " " + text)) for name, text in labels.items()}
    best = max(sorted(scores), key=lambda name: scores[name], default=None)
    return best if best and scores[best] >= threshold else None


def load_requests(path: Path = ROOT / "fixtures/requests.json") -> list[Request]:
    return [Request(**row) for row in json.loads(path.read_text())]


def evaluate(
    requests: Sequence[Request], labels: Mapping[str, str], threshold: int = 2
) -> tuple[list[Score], list[tuple[Request, str | None]]]:
    """Return a score per skill and every wrong pick, including skills opened for no reason."""
    picks = [(r, select(r.text, labels, threshold)) for r in requests]
    scores = []
    for name in labels:
        hits = sum(r.expected == name == pick for r, pick in picks)
        opened = sum(pick == name for _, pick in picks)
        needed = sum(r.expected == name for r, _ in picks)
        scores.append(Score(name, hits / opened if opened else None, hits / max(needed, 1)))
    return scores, [(r, pick) for r, pick in picks if pick != r.expected]
