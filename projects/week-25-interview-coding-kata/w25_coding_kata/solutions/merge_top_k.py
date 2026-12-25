"""Heap: merge ranked results from several search shards and keep the best k."""

import heapq
from collections.abc import Iterable


def merge_top_k(shards: list[Iterable[tuple[int, str]]], k: int) -> list[tuple[int, str]]:
    """Each shard is sorted by score, best first. O((shards + k) log shards).

    The heap holds one candidate per shard, so only k + shards results are ever read.
    """
    if k <= 0:
        return []
    streams = [iter(shard) for shard in shards]
    heap = []
    for number, stream in enumerate(streams):
        if (first := next(stream, None)) is not None:
            heap.append((-first[0], first[1], number))
    heapq.heapify(heap)
    best = []
    while heap:
        score, document, number = heap[0]
        best.append((-score, document))
        if len(best) == k:
            break
        following = next(streams[number], None)
        if following is None:
            heapq.heappop(heap)
        else:
            heapq.heapreplace(heap, (-following[0], following[1], number))
    return best
