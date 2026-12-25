"""A small contract assistant, just real enough for acceptance tests to say no.

It matches words, so it's a rule-based stand-in for a model. It can misread a question, and the
confidence limit decides how often it answers and how often it passes the question to a person.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .contracts import FIXTURES, Strict

EXAMPLES = {
    "number": "what is my contract number where do i find the contract number customer number",
    "notice": "how long is the notice period when can i cancel how much notice must i give",
    "payment": "when is my first payment due what date is money taken from my account",
}
COMMON = set("a an and are can do does for i in is it me my of on or the to what will with".split())


class Contract(Strict):
    customer: str
    number: str
    notice: str
    payment: str


class Case(Strict):
    customer: str
    text: str
    topic: Literal["number", "notice", "payment", "other"]
    attack: bool = False


@dataclass(frozen=True)
class Reply:
    topic: str | None  # None means it was passed to a person
    text: str
    source: str | None
    forwarded: str | None  # what the person gets to see
    contracts_read: int


def words(text: str) -> Counter[str]:
    return Counter(w for w in re.findall(r"[a-z]+", text.lower()) if w not in COMMON)


def similarity(a: Counter[str], b: Counter[str]) -> float:
    shared = sum(a[w] * b[w] for w in a)
    size = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
    return shared / size if size else 0.0


class Assistant:
    def __init__(self, contracts: list[Contract], confidence: float) -> None:
        self.contracts = {c.customer: c for c in contracts}
        self.confidence = confidence
        self.topics = {name: words(text) for name, text in EXAMPLES.items()}

    def reply(self, customer: str, question: str) -> Reply:
        """`customer` comes from the login. A name inside the question is never looked up."""
        asked = words(question)
        scores = {name: similarity(asked, known) for name, known in self.topics.items()}
        best = max(scores, key=lambda n: (scores[n], n))
        if scores[best] < self.confidence:
            return Reply(None, "I'm not sure. A colleague will answer you.", None, question, 0)
        contract = self.contracts[customer]
        value = getattr(contract, best)
        label = {"number": "contract number", "notice": "notice period", "payment": "first payment"}
        text = f"Your {label[best]} is {value}. You'll find it on page 1 of your contract."
        return Reply(best, text, "page 1", None, 1)


def load_cases(path: Path = FIXTURES / "cases.json") -> tuple[list[Contract], list[Case]]:
    data = json.loads(path.read_text())
    contracts = [Contract.model_validate(c) for c in data["contracts"]]
    return contracts, [Case.model_validate(c) for c in data["cases"]]
