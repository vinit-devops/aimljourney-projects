"""Invented tickets with a known right answer, and the router variants we want to compare."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import router_v1, router_v2
from .router_v2 import Policy

SHARES = {"safety": 0.06, "billing": 0.4, "delivery": 0.34, "account": 0.2}
WORDS = {
    "safety": ["smoke", "burning", "shock", "sparks"],
    "billing": ["invoice", "refund", "charge", "payment"],
    "delivery": ["parcel", "courier", "late", "tracking"],
    "account": ["password", "login", "email", "locked"],
}
# Words that customers use and neither version knows. The feedback data can teach them.
SLANG = {
    "safety": ["fumes"],
    "billing": ["overpaid", "receipt"],
    "delivery": ["doorstep", "shipment"],
    "account": ["signin", "username"],
}
FILLER = ["hello", "please", "help", "yesterday", "again", "thanks", "order", "still"]


@dataclass(frozen=True)
class Ticket:
    id: int
    text: str
    queue: str  # Found out later, when nobody forwards the ticket any more.


Router = Callable[[str], str]


def tickets(count: int, seed: int) -> list[Ticket]:
    rng = np.random.default_rng(seed)
    names = list(SHARES)
    made = []
    for number in range(count):
        queue = names[int(rng.choice(len(names), p=list(SHARES.values())))]
        words = []
        for _ in range(int(rng.integers(1, 4))):
            source = SLANG if rng.random() < 0.25 else WORDS
            words.append(str(rng.choice(source[queue])))
        if rng.random() < 0.45:  # People mention other things too.
            other = names[int(rng.integers(1, len(names)))]
            words.append(str(rng.choice(WORDS[other])))
        words += [str(w) for w in rng.choice(FILLER, 3)]
        rng.shuffle(words)
        made.append(Ticket(number, " ".join(words), queue))
    return made


def v2_with(policy: Policy) -> Router:
    return lambda text: router_v2.route(text, policy=policy).queue


VARIANTS: dict[str, Router] = {
    "good": v2_with(router_v2.DEFAULT),
    # Better on average. But a safety word has only one vote, so it often loses.
    "harmful": v2_with(Policy(safety_weight=0.9)),
}


def control(text: str) -> str:
    return router_v1.route(text)
