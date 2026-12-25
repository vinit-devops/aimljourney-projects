"""Recall@k, NDCG@k and a paired bootstrap interval, all averaged per query."""

from collections.abc import Collection, Mapping, Sequence

import numpy as np


def recall_at(ranked: Sequence[int], relevant: Collection[int], k: int = 10) -> float:
    """Share of the relevant items that made it into the first k places."""
    if not relevant:
        raise ValueError("a query without relevant items has no recall")
    return len(set(ranked[:k]) & set(relevant)) / len(relevant)


def ndcg_at(ranked: Sequence[int], grades: Mapping[int, int], k: int = 10) -> float:
    """Reward very useful items, and reward them more near the top. 1.0 is the ideal order."""

    def gain(values: Sequence[int]) -> float:
        return float(sum((2**g - 1) / np.log2(place + 2) for place, g in enumerate(values[:k])))

    ideal = gain(sorted(grades.values(), reverse=True))
    if not ideal:
        raise ValueError("a query without relevant items has no NDCG")
    return gain([grades.get(item, 0) for item in ranked]) / ideal


def paired_interval(
    before: Sequence[float], after: Sequence[float], seed: int = 0, rounds: int = 2000
) -> tuple[float, float, float]:
    """Mean gain with a 95% interval, resampling whole queries and not single results."""
    gain = np.asarray(after) - np.asarray(before)
    picks = np.random.default_rng(seed).integers(0, len(gain), (rounds, len(gain)))
    low, high = np.quantile(gain[picks].mean(axis=1), [0.025, 0.975])
    return float(gain.mean()), float(low), float(high)
