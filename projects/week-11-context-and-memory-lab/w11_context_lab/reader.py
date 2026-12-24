"""A scripted stand-in for a language model. It can only answer from the context it is given.

It picks the line that covers most of the question. On a tie it believes the last one, so a late
suggestion can beat an earlier decision. It knows a few synonyms, which the memory index does not.
"""

import re
from collections.abc import Sequence
from typing import NamedTuple

from .contracts import Item

UNKNOWN = "I don't know"
THRESHOLD = 0.6
STOP = frozenset(
    "a an and are as at be by do does for from far how in is it may of on or our should so "
    "still the to we what when where which who will with you your if".split()
)
SYNONYMS = {"peanut": "nut", "sit": "table", "wet": "rain", "weather": "rain"}


class Answer(NamedTuple):
    text: str
    refs: tuple[str, ...]


def content_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:[-.:@][a-z0-9]+)*", text.lower())
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words if w not in STOP}


def understand(text: str) -> set[str]:
    return {SYNONYMS.get(word, word) for word in content_words(text)}


def answer(question: str, context: Sequence[Item]) -> Answer:
    """Answer each part of the question on its own and join the parts."""
    parts: list[str] = []
    refs: list[str] = []
    evidence = [i for i in context if i.source not in ("rules", "question")]
    for part in question.split(" and "):
        wanted = understand(part)
        best, best_score = None, 0.0
        for item in evidence:
            score = len(wanted & understand(item.text)) / max(len(wanted), 1)
            if score >= THRESHOLD and score >= best_score:
                best, best_score = item, score
        parts.append(best.text if best else UNKNOWN)
        if best:
            refs.append(best.ref)
    return Answer(" | ".join(parts), tuple(refs))
