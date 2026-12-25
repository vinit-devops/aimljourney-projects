"""Held-out comparisons, and two ways to fool yourself with clicks."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from .data import Dataset, Ids, Query, Vector
from .metrics import ndcg_at, paired_interval, recall_at
from .ranking import SCORERS, Example, LinearRanker, Scorer, features, fit, fuse, labelled_examples
from .retrieve import Catalogue, top

Search = Callable[[Query], list[int]]


@dataclass(frozen=True)
class Result:
    name: str
    recall: list[float]
    ndcg: list[float]


def evaluate(name: str, search: Search, queries: list[Query]) -> Result:
    ranked = [search(q) for q in queries]
    recall = [recall_at(r, q.grades) for r, q in zip(ranked, queries, strict=True)]
    ndcg = [ndcg_at(r, q.grades) for r, q in zip(ranked, queries, strict=True)]
    return Result(name, recall, ndcg)


def compare(data: Dataset, catalogue: Catalogue, queries: list[Query]) -> list[Result]:
    """Baseline first. The ranker is trained on data.train only."""
    ranker = fit(labelled_examples(catalogue, data.train))
    systems: list[tuple[str, Search]] = [
        ("BM25 (baseline)", lambda q: top(catalogue.lexical(q.words), 10).tolist()),
        ("LSA", lambda q: top(catalogue.semantic(q.words), 10).tolist()),
        (
            "rank fusion",
            lambda q: fuse(
                top(catalogue.lexical(q.words), 50), top(catalogue.semantic(q.words), 50)
            ),
        ),
        ("learned ranker", lambda q: ranker.rank(catalogue, q)),
    ]
    return [evaluate(name, search, queries) for name, search in systems]


def candidate_recall(catalogue: Catalogue, queries: list[Query]) -> float:
    """The ceiling for stage two: no ranker can return what stage one didn't find."""
    found = [catalogue.candidates(q.words).tolist() for q in queries]
    scores = [recall_at(f, q.grades, len(f)) for f, q in zip(found, queries, strict=True)]
    return float(np.mean(scores))


def gain(before: Result, after: Result) -> tuple[float, float, float]:
    return paired_interval(before.recall, after.recall)


@dataclass(frozen=True)
class ClickLog:
    """A feature that looks harmless: how often was this result clicked for this query?"""

    clicks: dict[tuple[int, int], int]
    name: str = "past clicks"

    def score(self, catalogue: Catalogue, query: Query, candidates: Ids) -> Vector:
        return np.array([self.clicks.get((query.id, int(i)), 0) for i in candidates], dtype=float)


def leakage(data: Dataset, catalogue: Catalogue) -> list[Result]:
    """Score one ranker twice: with test-period clicks in the feature, and as users would see it."""
    rng = np.random.default_rng(7)
    clicks = {
        (q.id, item): int(rng.binomial(20, 0.15 * grade))
        for q in [*data.train, *data.test]
        for item, grade in q.grades.items()
    }
    known = {q.id for q in data.train}
    before_launch = {key: n for key, n in clicks.items() if key[0] in known}
    leaky: tuple[Scorer, ...] = (*SCORERS, ClickLog(clicks))
    model = fit(labelled_examples(catalogue, data.train, leaky), leaky)
    live = LinearRanker((*SCORERS, ClickLog(before_launch)), model.mean, model.scale, model.weights)
    clean = fit(labelled_examples(catalogue, data.train))
    return [
        evaluate("offline, clicks from the future", lambda q: model.rank(catalogue, q), data.test),
        evaluate("same model on new queries", lambda q: live.rank(catalogue, q), data.test),
        evaluate("model without the feature", lambda q: clean.rank(catalogue, q), data.test),
    ]


def click_training(
    data: Dataset, catalogue: Catalogue, steepness: float, sessions: int = 20
) -> list[Result]:
    """Train on simulated clicks on the BM25 order. People look at place p with chance 1/p^s."""
    rng = np.random.default_rng(11)
    naive, weighted = [], []
    for query in data.train:
        shown = top(catalogue.lexical(query.words), 20)
        looked = 1 / np.arange(1, 21) ** steepness
        useful = np.array([0.9 if int(i) in query.grades else 0.05 for i in shown])
        clicks = rng.binomial(sessions, looked * useful).astype(float)
        table = features(catalogue, query, shown)
        # A click far down is rare evidence, so it counts for more. The cap limits the noise.
        # A real system must estimate `looked`. Here we know it, because we invented it.
        rate = clicks / sessions
        naive.append(Example(table, rate, np.ones(20)))
        weighted.append(Example(table, np.minimum(rate / np.maximum(looked, 0.05), 1), np.ones(20)))
    models = {
        "clicks as they are": fit(naive),
        "clicks corrected for place": fit(weighted),
        "relevance labels": fit(labelled_examples(catalogue, data.train)),
    }
    return [
        evaluate(name, lambda q, m=model: m.rank(catalogue, q), data.test)
        for name, model in models.items()
    ]
