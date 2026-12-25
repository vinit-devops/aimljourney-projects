"""Propose a new policy from feedback, and accept it only if it helps on tickets it never saw."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

import numpy as np

from .router_v2 import DEFAULT, KNOWN, Policy
from .traffic import Router, Ticket, v2_with


def costs(router: Router, traffic: list[Ticket], misroute: float, triage: float) -> list[float]:
    """Cost of each ticket. Handing it to a person is cheaper than a wrong queue."""
    answers = [router(t.text) for t in traffic]
    return [
        triage if a == "triage" else misroute * (a != t.queue)
        for a, t in zip(answers, traffic, strict=True)
    ]


def learn_words(feedback: list[Ticket], minimum: int = 20, purity: float = 0.8) -> dict[str, str]:
    """Add words that nearly always belong to one queue and appear often enough to trust."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for ticket in feedback:
        for word in set(ticket.text.split()) - KNOWN.keys():
            counts[word][ticket.queue] += 1
    learned = {}
    for word, by_queue in sorted(counts.items()):
        queue, hits = by_queue.most_common(1)[0]
        if by_queue.total() >= minimum and hits / by_queue.total() >= purity:
            learned[word] = queue
    return learned


def memorize(feedback: list[Ticket], fallback: Router) -> Router:
    """An overfitted idea: look up the exact text from the past."""
    known = {ticket.text: ticket.queue for ticket in feedback}
    return lambda text: known.get(text) or fallback(text)


@dataclass(frozen=True)
class Verdict:
    name: str
    seen_saving: float  # Per ticket, on the feedback used to build the idea.
    saving: float  # Per ticket, on held-out feedback.
    low: float
    safety_change: float  # Difference in safety tickets sent to the wrong queue, held out.

    @property
    def accepted(self) -> bool:
        return self.low > 0 and self.safety_change <= 0


def judge(name: str, new: Router, old: Router, seen: list[Ticket], held_out: list[Ticket],
          misroute: float, triage: float) -> Verdict:  # fmt: skip
    def savings(traffic: list[Ticket]) -> np.ndarray:
        before = costs(old, traffic, misroute, triage)
        return np.array(before) - np.array(costs(new, traffic, misroute, triage))

    gain = savings(held_out)
    picks = np.random.default_rng(0).integers(0, len(gain), (1000, len(gain)))
    low = float(np.quantile(gain[picks].mean(axis=1), 0.025))
    safety = [t for t in held_out if t.queue == "safety"]

    def wrong(router: Router) -> int:
        return sum(router(t.text) not in (t.queue, "triage") for t in safety)

    change = (wrong(new) - wrong(old)) / max(len(safety), 1)
    return Verdict(name, float(savings(seen).mean()), float(gain.mean()), low, change)


def review_ideas(feedback: list[Ticket], misroute: float, triage: float) -> list[Verdict]:
    """Three ideas, one rule. Order matters: feedback is split by time, oldest first."""
    middle = len(feedback) // 2
    seen, held_out = feedback[:middle], feedback[middle:]
    old = v2_with(DEFAULT)
    limits = [n / 20 for n in range(1, 20)]
    best = min(
        limits,
        key=lambda x: sum(costs(v2_with(Policy(min_confidence=x)), seen, misroute, triage)),
    )
    learned = replace(DEFAULT, extra_words=learn_words(seen))
    ideas = {
        "memorize past tickets": memorize(seen, old),
        f"ask a person below {best:.2f}": v2_with(replace(DEFAULT, min_confidence=best)),
        f"learn {len(learned.extra_words)} new words": v2_with(learned),
    }
    return [judge(n, r, old, seen, held_out, misroute, triage) for n, r in ideas.items()]
