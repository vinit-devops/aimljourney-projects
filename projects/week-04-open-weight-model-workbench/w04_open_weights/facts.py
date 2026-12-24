"""Facts that change: a model that memorised them against a lookup that reads them."""

import random
from dataclasses import dataclass

import numpy as np

from .data import Dataset, featurize
from .model import Weights, logits, new_weights, train

HOURS = [15, 16, 17, 18, 19, 20]
DEPOTS = """Ashford Barrow Calder Dunmore Elland Foxley Garston Hexham Ilkley Jarrow Kendal Lydney
Malton Norwell Oakham Penrith Quorn Redcar Selby Thirsk Upton Ventnor Whitby Yarm""".split()
QUESTIONS = (
    "what is the latest drop-off at {}",
    "when does {} depot close for parcels",
    "cut-off time in {} please",
    "until when can I leave a parcel in {}",
    "is {} still open late",
    "how late does {} take a box",
    "tell me the closing hour of the {} depot",
)
UNSEEN_QUESTION = "how late can I hand in a parcel at {}"


@dataclass(frozen=True)
class FactScore:
    correct: int
    wrong: int
    no_answer: int


def first_hours(seed: int = 2) -> dict[str, int]:
    rng = random.Random(seed)
    return {depot: rng.choice(HOURS) for depot in DEPOTS}


def changed_hours(old: dict[str, int], changes: int, seed: int = 5) -> dict[str, int]:
    """Move some depots to a new hour and open one depot nobody trained on."""
    rng = random.Random(seed)
    new = dict(old)
    for depot in rng.sample(DEPOTS, changes):
        new[depot] = rng.choice([h for h in HOURS if h != old[depot]])
    new["Zennor"] = 17
    return new


def memorise(hours: dict[str, int], steps: int = 80) -> Weights:
    pairs = [(q.format(d), HOURS.index(h)) for d, h in hours.items() for q in QUESTIONS]
    data = Dataset([t for t, _ in pairs], np.array([label for _, label in pairs]))
    return train(new_weights(len(HOURS), seed=3), data, steps)


def ask_model(weights: Weights, text: str) -> int:
    return HOURS[int(logits(weights, featurize([text])).argmax())]


def ask_table(hours: dict[str, int], text: str) -> int | None:
    """Find the depot by exact name. It fails openly when the name is not there."""
    return next((hours[w] for w in text.split() if w in hours), None)


def questions(hours: dict[str, int], nicknames: int = 3) -> list[tuple[str, int]]:
    """One unseen wording per depot. A few customers shorten the name."""
    asked: list[tuple[str, int]] = []
    for i, (depot, hour) in enumerate(hours.items()):
        name = depot[:4] if i < nicknames else depot
        asked.append((UNSEEN_QUESTION.format(name), hour))
    return asked


def grade(answers: list[int | None], hours: dict[str, int]) -> FactScore:
    truth = [hour for _, hour in questions(hours)]
    correct = sum(a == t for a, t in zip(answers, truth, strict=True))
    missing = answers.count(None)
    return FactScore(correct, len(truth) - correct - missing, missing)


def compare_facts(changes: int) -> dict[str, dict[str, FactScore]]:
    old = first_hours()
    new = changed_hours(old, changes)
    model = memorise(old)
    retrained = memorise(new)
    texts_old = [q for q, _ in questions(old)]
    texts_new = [q for q, _ in questions(new)]
    return {
        "before the change": {
            "fine-tuned": grade([ask_model(model, t) for t in texts_old], old),
            "lookup": grade([ask_table(old, t) for t in texts_old], old),
        },
        "after the change": {
            "fine-tuned": grade([ask_model(model, t) for t in texts_new], new),
            "trained again": grade([ask_model(retrained, t) for t in texts_new], new),
            "lookup": grade([ask_table(new, t) for t in texts_new], new),
        },
    }
