"""Heap: merge ranked results from several search shards and keep the best k."""

from collections.abc import Iterable


def merge_top_k(shards: list[Iterable[tuple[int, str]]], k: int) -> list[tuple[int, str]]:
    """Return the best k results over all shards, best first, ties by document name.

    Each shard is an iterator sorted the same way. Reading a result costs a network call, so
    read at most k + len(shards) of them."""
    raise NotImplementedError
