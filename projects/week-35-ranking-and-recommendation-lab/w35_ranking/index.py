"""An inverted-file (IVF) index: compare a query with a few clusters instead of everything."""

from dataclasses import dataclass

import numpy as np

from .data import Ids, Vector
from .retrieve import top


@dataclass(frozen=True)
class IvfIndex:
    vectors: Vector
    centres: Vector
    lists: list[Ids]

    @classmethod
    def build(cls, vectors: Vector, clusters: int, rounds: int = 8, seed: int = 0) -> "IvfIndex":
        rng = np.random.default_rng(seed)
        centres = vectors[rng.choice(len(vectors), clusters, replace=False)]
        nearest = np.zeros(len(vectors), dtype=np.int64)
        for _ in range(rounds):
            nearest = (vectors @ centres.T).round(8).argmax(axis=1)
            sums = np.zeros_like(centres)
            np.add.at(sums, nearest, vectors)
            norms = np.linalg.norm(sums, axis=1, keepdims=True)
            centres = np.where(norms > 0, sums / np.maximum(norms, 1e-12), centres)
        nearest = (vectors @ centres.T).round(8).argmax(axis=1)
        return cls(vectors, centres, [np.flatnonzero(nearest == c) for c in range(clusters)])

    def search(self, query: Vector, k: int, probes: int) -> tuple[Ids, int]:
        """Return the best ids found, and how many vectors were compared, centres included."""
        near = top(self.centres @ query, probes)
        found = np.sort(np.concatenate([self.lists[c] for c in near]))
        best = found[top(self.vectors[found] @ query, k)]
        return best, len(self.centres) + len(found)


@dataclass(frozen=True)
class Probe:
    probes: int
    recall: float
    compared: float


def clustered_vectors(count: int, dimensions: int = 32, seed: int = 5) -> Vector:
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(max(2, count // 100), dimensions))
    vectors = centres[rng.integers(len(centres), size=count)]
    vectors = vectors + rng.normal(scale=1.6, size=vectors.shape)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def sweep(count: int, clusters: int, probes: list[int], queries: int = 100) -> list[Probe]:
    """Recall here means: how many of the true ten nearest did the shortcut find?"""
    everything = clustered_vectors(count + queries)
    vectors, asked = everything[:count], everything[count:]
    index = IvfIndex.build(vectors, clusters)
    exact = [set(top(vectors @ q, 10).tolist()) for q in asked]
    rows = []
    for number in probes:
        found = [index.search(q, 10, number) for q in asked]
        hits = [len(set(f[0].tolist()) & e) / 10 for f, e in zip(found, exact, strict=True)]
        rows.append(Probe(number, float(np.mean(hits)), float(np.mean([f[1] for f in found]))))
    return rows
