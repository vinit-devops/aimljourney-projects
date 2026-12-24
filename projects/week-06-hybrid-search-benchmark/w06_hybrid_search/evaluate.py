"""Score rankings and compare two methods query by query."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .corpus import Query
from .engine import Engine


@dataclass(frozen=True)
class Scores:
    ranks: list[int | None]  # Position of the right chunk in the top 10, or None.

    @property
    def recall_at_5(self) -> float:
        return float(np.mean([r is not None and r <= 5 for r in self.ranks]))

    @property
    def reciprocal(self) -> list[float]:
        return [1 / r if r else 0.0 for r in self.ranks]

    @property
    def mrr(self) -> float:
        return float(np.mean(self.reciprocal))


@dataclass(frozen=True)
class Comparison:
    better: int
    worse: int
    same: int
    difference: float
    p_value: float


def evaluate(engine: Engine, queries: Sequence[Query], method: str) -> Scores:
    ranks: list[int | None] = []
    for q in queries:
        found = engine.search(q.text, method, 10)
        target = engine.positions[q.relevant]
        ranks.append(found.index(target) + 1 if target in found else None)
    return Scores(ranks)


def compare(before: Scores, after: Scores, rounds: int = 10_000, seed: int = 7) -> Comparison:
    """Paired randomisation test on reciprocal rank.

    If the methods were equally good, each query's difference could as easily have had the other
    sign. The p-value is how often random signs give a difference at least this large.
    """
    if len(before.ranks) != len(after.ranks) or not before.ranks:
        raise ValueError("both methods must answer the same queries")
    gaps = np.array(after.reciprocal) - np.array(before.reciprocal)
    signs = np.random.default_rng(seed).choice([-1.0, 1.0], (rounds, len(gaps)))
    extreme = np.abs((signs * gaps).mean(axis=1)) >= abs(gaps.mean()) - 1e-12
    return Comparison(
        int((gaps > 0).sum()),
        int((gaps < 0).sum()),
        int((gaps == 0).sum()),
        float(gaps.mean()),
        float((extreme.sum() + 1) / (rounds + 1)),
    )
