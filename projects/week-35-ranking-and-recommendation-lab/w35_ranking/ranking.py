"""Stage two: score the candidates with small plugins, then put them in order."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .data import Ids, Query, Vector
from .retrieve import Catalogue, top


class Scorer(Protocol):
    """One signal. It gets the query and the candidates and returns one number for each."""

    @property
    def name(self) -> str: ...

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector: ...


@dataclass(frozen=True)
class Lexical:
    name: str = "bm25"

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector:
        return catalogue.lexical(query.words)[candidates]


@dataclass(frozen=True)
class Semantic:
    name: str = "lsa"

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector:
        return catalogue.semantic(query.words)[candidates]


@dataclass(frozen=True)
class Title:
    name: str = "title"

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector:
        return catalogue.title_overlap(query.words)[candidates]


@dataclass(frozen=True)
class Rating:
    name: str = "rating"

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector:
        return catalogue.ratings[candidates]


SCORERS: tuple[Scorer, ...] = (Lexical(), Semantic(), Title(), Rating())


def features(
    catalogue: Catalogue, query: Query, candidates: Ids, scorers: Sequence[Scorer] = SCORERS
) -> Vector:
    columns = []
    for scorer in scorers:
        column = np.asarray(scorer.score(catalogue, query, candidates), dtype=float)
        if column.shape != candidates.shape or not np.isfinite(column).all():
            raise ValueError(f"{scorer.name} must return one finite score per candidate")
        columns.append(column)
    return np.stack(columns, axis=1)


@dataclass(frozen=True)
class LinearRanker:
    scorers: tuple[Scorer, ...]
    mean: Vector
    scale: Vector
    weights: Vector

    def rank(self, catalogue: Catalogue, query: Query, k: int = 10) -> list[int]:
        candidates = catalogue.candidates(query.words)
        table = (features(catalogue, query, candidates, self.scorers) - self.mean) / self.scale
        return candidates[top(table @ self.weights, k)].tolist()


@dataclass(frozen=True)
class Example:
    """Candidates of one query. `target` is a label or a click, `weight` how much it counts."""

    table: Vector
    target: Vector
    weight: Vector


def fit(
    examples: Sequence[Example],
    scorers: tuple[Scorer, ...] = SCORERS,
    steps: int = 300,
    l2: float = 0.001,
) -> LinearRanker:
    """Pairwise logistic regression: learn which of two results for one query should be higher."""
    stacked = np.concatenate([example.table for example in examples])
    mean, scale = stacked.mean(axis=0), np.maximum(stacked.std(axis=0), 1e-9)
    differences, weights = [], []
    for example in examples:
        better, worse = np.nonzero(example.target[:, None] > example.target[None, :])
        differences.append((example.table[better] - example.table[worse]) / scale)
        weights.append(example.weight[better])
    pairs, importance = np.concatenate(differences), np.concatenate(weights)
    if not len(pairs):
        raise ValueError("training needs at least one better and one worse result per query")
    importance = importance / importance.sum()
    learned = np.zeros(pairs.shape[1])
    for _ in range(steps):
        wrong = 1 / (1 + np.exp(np.clip(pairs @ learned, -30, 30)))
        learned += 1.0 * (pairs.T @ (importance * wrong) - l2 * learned)
    return LinearRanker(scorers, mean, scale, learned)


def labelled_examples(
    catalogue: Catalogue, queries: Sequence[Query], scorers: Sequence[Scorer] = SCORERS
) -> list[Example]:
    examples = []
    for query in queries:
        found = catalogue.candidates(query.words)
        target = np.array([query.grades.get(int(i), 0) for i in found], dtype=float)
        table = features(catalogue, query, found, scorers)
        examples.append(Example(table, target, np.ones(len(found))))
    return examples


def fuse(first: Ids, second: Ids, k: int = 10, constant: int = 60) -> list[int]:
    """Reciprocal rank fusion: combine places, because the two kinds of score don't compare."""
    points: dict[int, float] = {}
    for ranking in (first, second):
        for place, item in enumerate(ranking.tolist(), 1):
            points[item] = points.get(item, 0.0) + 1 / (constant + place)
    return sorted(points, key=lambda item: (-round(points[item], 10), item))[:k]


def diversify(
    ranked: Sequence[int], relevance: Sequence[float], vectors: Vector, k: int, balance: float
) -> list[int]:
    """Maximal marginal relevance. balance=1 keeps the order, lower values punish near copies."""
    left, chosen = list(range(len(ranked))), list[int]()
    similar = vectors[list(ranked)] @ vectors[list(ranked)].T
    while left and len(chosen) < k:

        def value(i: int) -> float:
            copy = max((float(similar[i, j]) for j in chosen), default=0.0)
            return round(balance * relevance[i] - (1 - balance) * copy, 8)

        best = max(left, key=lambda i: (value(i), -i))
        chosen.append(best)
        left.remove(best)
    return [ranked[i] for i in chosen]
