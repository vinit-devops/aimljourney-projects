"""Wrong on purpose: the right answer, after pulling every result from every shard."""

from collections.abc import Iterable


def merge_top_k(shards: list[Iterable[tuple[int, str]]], k: int) -> list[tuple[int, str]]:
    everything = [result for shard in shards for result in shard]
    return sorted(everything, key=lambda r: (-r[0], r[1]))[: max(k, 0)]
