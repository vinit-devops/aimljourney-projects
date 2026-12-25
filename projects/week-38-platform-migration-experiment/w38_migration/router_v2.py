"""Version 2: every word votes, and the caller learns how sure the router is."""

from collections.abc import Mapping
from dataclasses import dataclass, field

VERSION = "2.0.0"
QUEUES = ("safety", "billing", "delivery", "account")
_WORDS = {
    "safety": ("smoke", "burning", "shock", "sparks"),
    "billing": ("invoice", "refund", "charge", "payment"),
    "delivery": ("parcel", "courier", "late", "tracking"),
    "account": ("password", "login", "email", "locked"),
}
KNOWN = {word: queue for queue, words in _WORDS.items() for word in words}


@dataclass(frozen=True)
class Policy:
    """Behaviour we want to change without a new release."""

    safety_weight: float = 4.0  # A burning device matters more than a late parcel.
    min_confidence: float = 0.0  # Below this, a person decides.
    extra_words: Mapping[str, str] = field(default_factory=dict)  # Learned word to queue.


@dataclass(frozen=True)
class Decision:
    queue: str
    confidence: float
    reasons: tuple[str, ...]


DEFAULT = Policy()


def route(ticket: str, *, policy: Policy = DEFAULT) -> Decision:
    if not ticket.strip():
        raise ValueError("a ticket needs some text")
    known = {**policy.extra_words, **KNOWN}  # A learned word can't redefine a built-in one.
    hits = [(word, known[word]) for word in ticket.lower().split() if word in known]
    votes: dict[str, float] = dict.fromkeys(QUEUES, 0.0)
    for _, queue in hits:
        votes[queue] += policy.safety_weight if queue == "safety" else 1.0
    if not hits:
        return Decision("triage" if policy.min_confidence > 0 else "billing", 0.0, ())
    # Ties go to the queue that comes last in the alphabet, so the result never depends on order.
    best = max(QUEUES, key=lambda queue: (votes[queue], queue))
    confidence = round(votes[best] / sum(votes.values()), 3)
    if confidence < policy.min_confidence:
        best = "triage"
    return Decision(best, confidence, tuple(word for word, _ in hits))
