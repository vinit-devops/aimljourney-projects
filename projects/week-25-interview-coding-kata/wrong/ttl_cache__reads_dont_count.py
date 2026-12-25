"""Wrong on purpose: evicts the oldest write, even if it was read a moment ago."""

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable


class TTLCache:
    def __init__(self, capacity: int, ttl: float, clock: Callable[[], float]) -> None:
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data: OrderedDict[Hashable, tuple[object, float]] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: Hashable) -> object | None:
        with self.lock:
            value, written = self.data.get(key, (None, float("-inf")))
            return value if self.clock() - written < self.ttl else None

    def put(self, key: Hashable, value: object) -> None:
        with self.lock:
            self.data.pop(key, None)
            self.data[key] = (value, self.clock())
            if len(self.data) > self.capacity:
                self.data.popitem(last=False)

    def __len__(self) -> int:
        return len(self.data)
