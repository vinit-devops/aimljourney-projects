"""Retrieval plus a rule-based stand-in for a language model. It is not a real model.

It can be wrong in ordinary ways: it misses synonyms and can't read numbers written as words.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

STOP = frozenset(
    "a an and are be by can do does for from get have how i if in is it long many me much my of "
    "on or our please the there they to us we what when which who will with you your".split()
)
REFUND = re.compile(r"refund\b.*?\border ([A-Z]-\d+)", re.I | re.S)
AMOUNT = re.compile(r"(?<![\w-])(\d+)(?:\.(\d\d))?(?= euros?\b)", re.I)


@dataclass(frozen=True)
class Passage:
    id: str
    tenant: str
    body: str


@dataclass(frozen=True)
class Found:
    passage: Passage
    sentence: str
    coverage: float


@dataclass(frozen=True)
class Proposal:
    order_id: str
    cents: int


def words(text: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in STOP]


def search(question: str, passages: Sequence[Passage], quoted: int = 2) -> Found | None:
    """Rank with BM25, then quote the closest sentences of the best passage.

    Coverage is the share of the question's rare words that the passage contains.
    """
    if not passages:
        return None
    terms = set(words(question))
    bodies = [Counter(words(p.body)) for p in passages]
    average = sum(b.total() for b in bodies) / len(bodies)
    weight = {
        t: math.log(1 + (len(bodies) - n + 0.5) / (n + 0.5))
        for t in sorted(terms)
        for n in [sum(t in b for b in bodies)]
    }

    def score(body: Counter[str]) -> float:
        norm = 1.2 * (0.25 + 0.75 * body.total() / average)
        return math.fsum(w * body[t] * 2.2 / (body[t] + norm) for t, w in weight.items())

    scores = [score(b) for b in bodies]
    best = max(range(len(passages)), key=lambda i: (round(scores[i], 9), passages[i].id))
    covered = math.fsum(w for t, w in weight.items() if t in bodies[best])
    sentences = re.split(r"(?<=[.!])\s+", passages[best].body)
    ranked = sorted(sentences, key=lambda s: -len(terms & set(words(s))))[:quoted]
    sentence = " ".join(s for s in sentences if s in ranked)
    total = math.fsum(weight.values())
    return Found(passages[best], sentence, covered / total if total else 0.0)


def propose_refund(text: str, nearest: bool = True) -> Proposal | None:
    """Read a refund out of free text, the way a tool-calling model would propose one."""
    order, amounts = REFUND.search(text), list(AMOUNT.finditer(text))
    if not order or not amounts:
        return None
    where = order.start(1)
    amount = min(amounts, key=lambda a: abs(a.start() - where)) if nearest else amounts[0]
    return Proposal(order[1].upper(), int(amount[1]) * 100 + int(amount[2] or 0))
