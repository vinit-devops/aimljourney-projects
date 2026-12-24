"""Small embeddings learned from this library and its old tickets (latent semantic analysis).

Words that appear in the same tickets and articles get similar vectors, so "wifi" lands near
"wireless". It is a real learned embedding from the 1990s. A modern one learns from far more text.
"""

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

from .corpus import KNOWLEDGE, words

Matrix = NDArray[np.float64]


class Embedder:
    def __init__(self, texts: Sequence[str], dimensions: int = 40) -> None:
        self.vocabulary = {w: i for i, w in enumerate(sorted({w for t in texts for w in words(t)}))}
        present = np.array([self._count(t) > 0 for t in texts])
        self.idf = np.log((1 + len(texts)) / (1 + present.sum(0))) + 1
        table = np.array([self._weigh(t) for t in texts])
        # Keep the directions that explain most of which words occur together.
        _, _, directions = np.linalg.svd(table, full_matrices=False)
        self.directions = directions[:dimensions].T

    def _count(self, text: str) -> Matrix:
        out = np.zeros(len(self.vocabulary))
        for word in words(text):
            if word in self.vocabulary:
                out[self.vocabulary[word]] += 1
        return out

    def _weigh(self, text: str) -> Matrix:
        return np.log1p(self._count(text)) * self.idf

    def embed(self, texts: Sequence[str]) -> Matrix:
        vectors = np.array([self._weigh(t) @ self.directions for t in texts])
        # A text with no known words becomes zeros, which match nothing.
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)


def train_embedder(chunk_texts: Sequence[str], dimensions: int = 40) -> Embedder:
    tickets = [f"{t['customer']} {t['agent']}" for t in KNOWLEDGE["tickets"]]
    return Embedder([*chunk_texts, *tickets], dimensions)
