"""BM25: rank by shared words, giving rare words more weight and long chunks less."""

import math
from collections import Counter
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

from .corpus import words

Scores = NDArray[np.float64]


class BM25:
    def __init__(self, texts: Sequence[str], k1: float = 1.2, b: float = 0.75) -> None:
        if not texts:
            raise ValueError("nothing to index")
        counts = [Counter(words(t)) for t in texts]
        lengths = np.array([c.total() for c in counts], dtype=float)
        average = lengths.mean() or 1.0
        # k1 limits how much repeating a word helps. b sets how strongly length counts against.
        damping = k1 * (1 - b + b * lengths / average)
        self.size = len(texts)
        self.postings: dict[str, list[tuple[int, float]]] = {}
        found_in = Counter(word for c in counts for word in c)
        self.idf = {w: math.log(1 + (self.size - n + 0.5) / (n + 0.5)) for w, n in found_in.items()}
        for i, c in enumerate(counts):
            for word, n in c.items():
                weight = self.idf[word] * n * (k1 + 1) / (n + float(damping[i]))
                self.postings.setdefault(word, []).append((i, weight))

    def scores(self, query: str) -> Scores:
        out = np.zeros(self.size)
        for word in words(query):
            for i, weight in self.postings.get(word, ()):
                out[i] += weight
        return out
