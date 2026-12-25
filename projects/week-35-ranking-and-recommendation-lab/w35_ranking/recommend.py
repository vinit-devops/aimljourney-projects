"""Recommendations without a query: people who viewed this also viewed that."""

from dataclasses import dataclass

import numpy as np

from .data import Item, Vector
from .metrics import recall_at
from .ranking import diversify
from .retrieve import top


@dataclass(frozen=True)
class Recommender:
    together: Vector
    views: Vector

    @classmethod
    def fit(cls, histories: list[list[int]], items: int) -> "Recommender":
        seen = np.zeros((len(histories), items))
        for row, history in enumerate(histories):
            seen[row, history] = 1
        views = seen.sum(axis=0)
        together = seen.T @ seen
        np.fill_diagonal(together, 0)
        # Without this division the most popular item would be "related" to everything.
        size = np.sqrt(np.maximum(views, 1))
        return cls(together / size[:, None] / size[None, :], views)

    def popular(self, history: list[int], k: int = 10) -> list[int]:
        scores = self.views.copy()
        scores[history] = -1
        return top(scores, k).tolist()

    def scores(self, history: list[int]) -> Vector:
        scores = self.together[history].sum(axis=0)
        # Popularity breaks ties, and it is all we have for a person or item we know nothing about.
        scores += self.views / max(self.views.max(), 1) * 1e-3
        scores[history] = -1
        return scores

    def related(self, history: list[int], k: int = 10) -> list[int]:
        if not history:
            return self.popular([], k)
        return top(self.scores(history), k).tolist()


@dataclass(frozen=True)
class Outcome:
    name: str
    recall: float
    topics: float


def compare_recommenders(
    histories: list[list[int]], items: list[Item], vectors: Vector, balance: float = 0.5
) -> list[Outcome]:
    """Hide everybody's last view and try to predict it. Only earlier views are used to learn."""
    past = [h[:-1] for h in histories]
    model = Recommender.fit(past, len(items))

    def varied(history: list[int]) -> list[int]:
        scores = model.scores(history)
        pool = top(scores, 30)
        relevance = (scores[pool] / max(float(scores[pool[0]]), 1e-9)).tolist()
        return diversify(pool.tolist(), relevance, vectors, 10, balance)

    systems = {
        "most popular": model.popular,
        "viewed together": model.related,
        "viewed together, varied": varied,
    }
    rows = []
    for name, recommend in systems.items():
        lists = [recommend(h) for h in past]
        hits = [recall_at(r, [h[-1]]) for r, h in zip(lists, histories, strict=True)]
        topics = [len({items[i].topic for i in r}) for r in lists]
        rows.append(Outcome(name, float(np.mean(hits)), float(np.mean(topics))))
    return rows
