"""Rule-based stand-ins for a language model: two answer writers.

Neither one sees the labels. The `copy` writer quotes sentences, so what it says is always in
the evidence, but it can quote the wrong sentence. The `careless` writer also changes some
numbers, the way a model sometimes does.
"""

import re
from typing import Literal

from .retrieve import sentences, words

Writer = Literal["copy", "careless"]


def write_answer(question: str, context: dict[str, str], writer: Writer = "copy") -> list[str]:
    """Quote the best sentence from each passage. Each quoted sentence is one claim."""
    claims = [_best_sentence(question, text) for text in context.values()]
    if writer == "careless":
        return [_change_number(c) if n % 3 == 1 else c for n, c in enumerate(claims)]
    return claims


def _best_sentence(question: str, text: str) -> str:
    """Most shared word stems wins. A question about an amount or a time prefers a number."""
    wants_number = re.match(
        r"(how (many|much|long|often|quickly|soon|fast)|when|after|for how)", question.lower()
    )
    # Every sentence is about the passage's subject, so the subject's own words don't count.
    subject = {_stem(w) for w in words(" ".join(text.split()[:3]))}
    asked = {_stem(w) for w in words(question)} - subject

    def fit(sentence: str) -> tuple[float, int]:
        found = {_stem(w) for w in words(sentence)}
        bonus = 0.5 if wants_number and re.search(r"\d", sentence) else 0.0
        return len(asked & found) + bonus, len(found - asked)

    return max(sentences(text), key=fit)


def _stem(word: str) -> str:
    return word[:5]


def _change_number(claim: str) -> str:
    return re.sub(r"\b\d+\b", lambda m: str(int(m.group()) + 1), claim, count=1)
