"""Retrieval metrics and agreement metrics, each small enough to check by hand."""

import math
from collections.abc import Sequence
from dataclasses import dataclass


def recall_at_k(ranked: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """Share of the needed passages found in the first k."""
    if not relevant:
        raise ValueError("recall needs at least one relevant passage")
    return len(set(ranked[:k]) & set(relevant)) / len(set(relevant))


def all_found_at_k(ranked: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """1 only when every needed passage is there. Half the evidence can't answer a chain."""
    return float(recall_at_k(ranked, relevant, k) == 1.0)


def reciprocal_rank(ranked: Sequence[str], relevant: Sequence[str]) -> float:
    """1 divided by the position of the first relevant passage, or 0."""
    return next((1 / i for i, p in enumerate(ranked, 1) if p in relevant), 0.0)


def ndcg_at_k(ranked: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """Rewards relevant passages near the top, as a share of the best possible order."""
    gain = sum(1 / math.log2(i + 1) for i, p in enumerate(ranked[:k], 1) if p in relevant)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, len(set(relevant))) + 1))
    return gain / ideal


@dataclass(frozen=True)
class Agreement:
    """The grader against human labels. "Positive" means the claim was called supported."""

    true_positive: int
    false_positive: int
    false_negative: int
    true_negative: int

    @property
    def total(self) -> int:
        return self.true_positive + self.false_positive + self.false_negative + self.true_negative

    @property
    def accuracy(self) -> float:
        return (self.true_positive + self.true_negative) / self.total

    @property
    def missed_unsupported(self) -> float:
        """Share of unsupported claims the grader waved through. The costly mistake."""
        return self.false_positive / (self.false_positive + self.true_negative)

    @property
    def kappa(self) -> float:
        """Agreement beyond what two labellers with these habits would reach by luck."""
        yes = (self.true_positive + self.false_positive) * (
            self.true_positive + self.false_negative
        )
        no = (self.true_negative + self.false_negative) * (self.true_negative + self.false_positive)
        chance = (yes + no) / self.total**2
        return 1.0 if chance == 1 else (self.accuracy - chance) / (1 - chance)


def agreement(human: Sequence[bool], grader: Sequence[bool]) -> Agreement:
    pairs = list(zip(human, grader, strict=True))
    return Agreement(
        true_positive=pairs.count((True, True)),
        false_positive=pairs.count((False, True)),
        false_negative=pairs.count((True, False)),
        true_negative=pairs.count((False, False)),
    )
