"""130 labelled questions and an exact test for whether a change made answers worse."""

import random
from dataclasses import dataclass
from math import comb

from .service import AnswerService, load_topics


@dataclass(frozen=True)
class Case:
    id: str
    style: str
    tenant: str
    question: str
    expected: str | None  # a document, or None when the service should refuse


def cases() -> list[Case]:
    """Four phrasings per topic and tenant, plus ten questions nobody can answer."""
    found: list[Case] = []
    for topic in load_topics():
        # Dropping the middle letter is a typing mistake that matches no document.
        middle = len(topic.noun) // 2
        typo = topic.noun[:middle] + topic.noun[middle + 1 :]
        phrasings = {
            "direct": f"What is the rule for the {topic.noun}?",
            "plural": f"How do {topic.noun}s work?",
            "synonym": f"Tell me about the {topic.synonym}",
            "typo": f"{typo} {topic.detail}",
        }
        for tenant in topic.facts:
            for style, question in phrasings.items():
                name = f"{tenant}-{topic.noun}-{style}"
                found.append(Case(name, style, tenant, question, topic.noun))
    unknown = ("volcano", "opera", "penguin", "tax haven", "chess opening")
    for tenant in ("north", "south"):
        for subject in unknown:
            question = f"Tell me about the {subject}"
            found.append(Case(f"{tenant}-{subject}", "unknown", tenant, question, None))
    return found


def run_cases(service: AnswerService) -> dict[str, bool]:
    results: dict[str, bool] = {}
    for case in cases():
        reply = service.ask(f"demo-{case.tenant}", case.question)
        results[case.id] = reply.document_id == case.expected
    return results


@dataclass(frozen=True)
class Comparison:
    before: float
    after: float
    fixed: int
    broken: int
    p_worse: float


def p_value_worse(broken: int, fixed: int) -> float:
    """Exact one-sided McNemar test. Only cases that changed carry information.

    If the release changed nothing overall, each changed case is a coin toss. This is the chance
    of at least `broken` heads in `broken + fixed` tosses.
    """
    changed = broken + fixed
    return sum(comb(changed, k) for k in range(broken, changed + 1)) / 2**changed


def compare(before: dict[str, bool], after: dict[str, bool]) -> Comparison:
    if before.keys() != after.keys():
        raise ValueError("both releases must answer the same cases")
    fixed = sum(after[c] and not before[c] for c in before)
    broken = sum(before[c] and not after[c] for c in before)
    count = len(before)
    return Comparison(
        sum(before.values()) / count,
        sum(after.values()) / count,
        fixed,
        broken,
        p_value_worse(broken, fixed),
    )


def detection_rate(
    count: int, broken_share: float, fixed_share: float, alpha: float = 0.05, runs: int = 2000
) -> float:
    """Simulate how often a test set of this size notices a release that is truly worse."""
    if count < 1 or min(broken_share, fixed_share) < 0 or broken_share + fixed_share > 1:
        raise ValueError("shares must be positive and add up to at most 1")
    rng = random.Random(24)
    noticed = 0
    for _ in range(runs):
        draws = [rng.random() for _ in range(count)]
        broken = sum(d < broken_share for d in draws)
        fixed = sum(broken_share <= d < broken_share + fixed_share for d in draws)
        noticed += p_value_worse(broken, fixed) < alpha
    return noticed / runs
