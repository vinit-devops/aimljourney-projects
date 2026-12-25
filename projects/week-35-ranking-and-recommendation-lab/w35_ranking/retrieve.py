"""Stage one: find a few hundred candidates cheaply. Missing an item here can't be repaired."""

from collections import Counter

import numpy as np

from .data import Ids, Item, Vector


def top(scores: Vector, k: int) -> Ids:
    """Best k positions. Rounding plus the id as tie-breaker keeps the order the same everywhere."""
    return np.lexsort((np.arange(len(scores)), -scores.round(8)))[:k]


class Catalogue:
    """BM25 for exact words, and latent semantic analysis (LSA) for words that travel together."""

    def __init__(self, items: list[Item], dimensions: int = 120) -> None:
        self.items = items
        self.vocabulary = {w: i for i, w in enumerate(sorted({w for x in items for w in x.text}))}
        counts = np.zeros((len(items), len(self.vocabulary)))
        for row, item in enumerate(items):
            for word, count in Counter(item.text).items():
                counts[row, self.vocabulary[word]] = count
        found_in = (counts > 0).sum(axis=0)
        self.idf = np.log(1 + (len(items) - found_in + 0.5) / (found_in + 0.5))
        length = counts.sum(axis=1, keepdims=True)
        k1, b = 1.2, 0.75
        damping = k1 * (1 - b + b * length / length.mean())
        self.bm25_weights = self.idf * counts * (k1 + 1) / (counts + damping)
        # LSA learns its directions from item text alone. No query or label is involved.
        weighted = counts * self.idf
        weighted /= np.linalg.norm(weighted, axis=1, keepdims=True)
        self.directions = np.linalg.svd(weighted, full_matrices=False)[2][:dimensions]
        self.vectors = self._unit(weighted @ self.directions.T)
        self.titles = np.zeros_like(counts)
        for row, item in enumerate(items):
            for word in item.title:
                self.titles[row, self.vocabulary[word]] = 1
        self.ratings = np.array([item.rating for item in items])

    @staticmethod
    def _unit(vectors: Vector) -> Vector:
        return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)

    def _counts(self, words: list[str]) -> Vector:
        vector = np.zeros(len(self.vocabulary))
        for word in words:
            if word in self.vocabulary:  # Nobody has written every word a person might type.
                vector[self.vocabulary[word]] += 1
        return vector

    def lexical(self, words: list[str]) -> Vector:
        return self.bm25_weights @ self._counts(words)

    def semantic(self, words: list[str]) -> Vector:
        return self.vectors @ self._unit((self._counts(words) * self.idf) @ self.directions.T)

    def title_overlap(self, words: list[str]) -> Vector:
        return self.titles @ self._counts(words)

    def candidates(self, words: list[str], each: int = 50) -> Ids:
        """Union of both lists. Each one finds items that the other misses."""
        return np.union1d(top(self.lexical(words), each), top(self.semantic(words), each))
