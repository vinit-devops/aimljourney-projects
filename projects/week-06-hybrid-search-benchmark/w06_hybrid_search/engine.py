"""Combine keyword and vector rankings, then rerank the best candidates."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from .corpus import Chunk, Query, words
from .dense import Embedder, Matrix, train_embedder
from .lexical import BM25, Scores

METHODS = ("bm25", "dense", "hybrid", "rerank")


def ranking(scores: Scores) -> list[int]:
    """Best first. Chunks that scored nothing are left out, so they never count as a match."""
    order = np.argsort(-np.round(scores, 9), kind="stable")
    return [int(i) for i in order if scores[i] > 1e-9]


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[int]], k: int = 60, weights: Sequence[float] | None = None
) -> list[int]:
    """Add 1 / (k + rank) from each list. It needs no agreement between their score scales."""
    totals: dict[int, float] = {}
    for ranked, weight in zip(rankings, weights or [1.0] * len(rankings), strict=True):
        for position, item in enumerate(ranked, start=1):
            totals[item] = totals.get(item, 0.0) + weight / (k + position)
    return sorted(totals, key=lambda i: (-round(totals[i], 12), i))


@dataclass
class Engine:
    """One index over the chunks, with or without their context added."""

    chunks: list[Chunk]
    contextual: bool = True
    vectors: Matrix | None = None
    depth: int = 20  # How many candidates each method passes on.
    k: int = 60
    texts: list[str] = field(init=False)

    def __post_init__(self) -> None:
        self.texts = [f"{c.context} {c.text}" if self.contextual else c.text for c in self.chunks]
        self.bm25 = BM25(self.texts)
        self.embedder: Embedder = train_embedder(self.texts)
        if self.vectors is None:
            self.vectors = self.embedder.embed(self.texts)
        self.positions = {c.id: i for i, c in enumerate(self.chunks)}
        self.word_sets = [set(words(t)) for t in self.texts]
        self.reranker: NDArray[np.float64] | None = None

    def _dense_scores(self, text: str) -> Scores:
        assert self.vectors is not None
        return self.vectors @ self.embedder.embed([text])[0]

    def search(self, text: str, method: str, k: int = 10) -> list[int]:
        if method not in METHODS:
            raise ValueError(f"unknown method {method!r}")
        if method == "bm25":
            return ranking(self.bm25.scores(text))[:k]
        if method == "dense":
            return ranking(self._dense_scores(text))[:k]
        lists = [
            ranking(s)[: self.depth] for s in (self.bm25.scores(text), self._dense_scores(text))
        ]
        fused = reciprocal_rank_fusion(lists, self.k)
        if method == "hybrid":
            return fused[:k]
        if self.reranker is None:
            raise RuntimeError("train the reranker first")
        candidates = fused[: self.depth]
        scores = self._features(text, candidates) @ self.reranker
        order = np.argsort(-np.round(scores, 9), kind="stable")
        return [candidates[i] for i in order][:k]

    def _features(self, text: str, candidates: Sequence[int]) -> Matrix:
        """Look at the query and each chunk together, which neither index can do."""
        asked = list(dict.fromkeys(words(text)))
        rarity = np.array([self.bm25.idf.get(w, 0.0) for w in asked])
        total = rarity.sum() or 1.0
        lexical, dense = self.bm25.scores(text), self._dense_scores(text)
        rows: list[list[float]] = []
        for i in candidates:
            present = np.array([w in self.word_sets[i] for w in asked])
            rows.append(
                [
                    float(rarity[present].sum() / total),  # Share of the query's rare words here.
                    float(present.all()),
                    float(lexical[i] / (lexical.max() or 1.0)),
                    float(dense[i]),
                    float("fix" in asked and "fix" in self.word_sets[i]),
                ]
            )
        return np.array(rows).reshape(-1, 5)

    def train_reranker(self, queries: Sequence[Query], steps: int = 300, rate: float = 0.5) -> None:
        """Logistic regression on pairs: the right chunk should beat every other candidate."""
        pairs: list[Matrix] = []
        for q in queries:
            candidates = self.search(q.text, "hybrid", self.depth)
            target = self.positions[q.relevant]
            if target not in candidates:
                continue
            rows = self._features(q.text, candidates)
            best = candidates.index(target)
            pairs.append(rows[best] - np.delete(rows, best, axis=0))
        if not pairs:
            raise ValueError("no training query found its chunk")
        gaps = np.concatenate(pairs)
        weights = np.zeros(gaps.shape[1])
        for _ in range(steps):
            wrong = 1 / (1 + np.exp(gaps @ weights))
            weights += rate * (gaps.T @ wrong / len(gaps) - 0.001 * weights)
        self.reranker = weights
