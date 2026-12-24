"""A small HNSW index: walk a graph of near neighbours instead of comparing with everything.

Sparse upper layers give long jumps and the bottom layer holds every vector. This keeps the core
of the algorithm. It leaves out deletion, saving to disk and adding vectors after the build.
"""

import heapq
import math
import random

import numpy as np
from numpy.typing import NDArray

from .embed import Vector, similarities


class Graph:
    def __init__(
        self,
        vectors: NDArray[np.float32],
        links: int = 8,
        build_width: int = 40,
        diverse: bool = True,
        seed: int = 0,
    ) -> None:
        if links < 2:
            raise ValueError("links must be at least 2")
        self.links, self.build_width, self.diverse = links, build_width, diverse
        self.rng = random.Random(seed)
        self.layers: list[dict[int, list[int]]] = []
        self.entry = -1
        self.comparisons = 0
        self.vectors = vectors
        for i in range(len(vectors)):
            self._add(i)
        self.comparisons = 0

    def _scores(self, ids: list[int], query: Vector) -> list[float]:
        self.comparisons += len(ids)
        return similarities(self.vectors[ids], query).tolist()

    def _walk(self, query: Vector, starts: list[int], width: int, layer: int) -> list[int]:
        """Best-first search that keeps the `width` best nodes seen, best first."""
        links = self.layers[layer]
        seen = set(starts)
        scored = list(zip(self._scores(starts, query), starts, strict=True))
        # Python's heap returns the smallest item, so the frontier stores negated scores.
        frontier = [(-s, i) for s, i in scored]
        best = [(s, -i) for s, i in scored]
        heapq.heapify(frontier)
        heapq.heapify(best)
        while frontier:
            score, node = heapq.heappop(frontier)
            if len(best) >= width and -score < best[0][0]:
                break  # The nearest unexplored node is worse than everything we would keep.
            fresh = [n for n in links[node] if n not in seen]
            seen.update(fresh)
            for s, n in zip(self._scores(fresh, query), fresh, strict=True) if fresh else ():
                if len(best) < width or s > best[0][0]:
                    heapq.heappush(frontier, (-s, n))
                    heapq.heappush(best, (s, -n))
                    if len(best) > width:
                        heapq.heappop(best)
        return [-i for _, i in sorted(best, reverse=True)]

    def _add(self, node: int) -> None:
        query = self.vectors[node]
        # Each layer holds roughly 1/links of the nodes in the layer below.
        height = int(-math.log(1 - self.rng.random()) / math.log(self.links))
        starts = [self.entry] if self.layers else []
        for layer in range(len(self.layers) - 1, -1, -1):
            width = self.build_width if layer <= height else 1
            found = self._walk(query, starts, width, layer)
            if layer <= height:
                self._connect(node, self._choose(node, found, self.links), layer)
            starts = found
        while len(self.layers) <= height:
            self.layers.append({node: []})
            self.entry = node

    def _connect(self, node: int, neighbours: list[int], layer: int) -> None:
        links = self.layers[layer]
        links[node] = list(neighbours)
        limit = self.links * (2 if layer == 0 else 1)
        for other in neighbours:
            links[other].append(node)
            if len(links[other]) > limit:
                links[other] = self._choose(other, links[other], limit)

    def _choose(self, node: int, candidates: list[int], limit: int) -> list[int]:
        """Prefer neighbours in different directions.

        Taking only the nearest ones links a group of similar paragraphs to itself and to nothing
        else, and a search that enters another group can never reach it.
        """
        scores = dict(zip(candidates, self._scores(candidates, self.vectors[node]), strict=True))
        ranked = sorted(candidates, key=lambda i: (-scores[i], i))
        if not self.diverse:
            return ranked[:limit]
        chosen: list[int] = []
        for i in ranked:
            if len(chosen) == limit:
                break
            # Skip a candidate that sits closer to a neighbour we already have than to us.
            if not chosen or max(self._scores(chosen, self.vectors[i])) < scores[i]:
                chosen.append(i)
        return chosen

    def search(self, query: Vector, k: int, width: int) -> list[int]:
        """Return about `k` near neighbours. A larger `width` finds more of the true ones."""
        if k < 1 or width < k:
            raise ValueError("width must be at least k, and k at least 1")
        if not self.layers:
            return []
        starts = [self.entry]
        for layer in range(len(self.layers) - 1, 0, -1):
            starts = self._walk(query, starts, 1, layer)
        return self._walk(query, starts, width, 0)[:k]
