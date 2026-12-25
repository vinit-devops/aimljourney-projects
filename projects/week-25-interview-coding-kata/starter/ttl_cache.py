"""Low-level design: an answer cache with a size limit and an age limit."""

from collections.abc import Callable, Hashable


class TTLCache:
    """Hold at most `capacity` entries, each for less than `ttl` seconds after its last put.

    get returns None for a missing or expired key and counts as a use. When full, put removes
    expired entries first, then the least recently used one. Safe to call from many threads.
    """

    def __init__(self, capacity: int, ttl: float, clock: Callable[[], float]) -> None:
        raise NotImplementedError

    def get(self, key: Hashable) -> object | None:
        raise NotImplementedError

    def put(self, key: Hashable, value: object) -> None:
        raise NotImplementedError

    def __len__(self) -> int:
        raise NotImplementedError
