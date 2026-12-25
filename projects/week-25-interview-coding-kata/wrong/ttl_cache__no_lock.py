"""Wrong on purpose: correct in one thread, but two threads can both see one free place."""

from collections import OrderedDict
from collections.abc import Callable, Hashable


class TTLCache:
    def __init__(self, capacity: int, ttl: float, clock: Callable[[], float]) -> None:
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data: OrderedDict[Hashable, tuple[object, float]] = OrderedDict()

    def drop_expired(self) -> None:
        now = self.clock()
        for key in [k for k, (_, written) in self.data.items() if now - written >= self.ttl]:
            del self.data[key]

    def get(self, key: Hashable) -> object | None:
        self.drop_expired()
        if key not in self.data:
            return None
        self.data.move_to_end(key)
        return self.data[key][0]

    def put(self, key: Hashable, value: object) -> None:
        self.drop_expired()
        if key not in self.data and len(self.data) >= self.capacity:
            self.data.popitem(last=False)
        self.data[key] = (value, self.clock())
        self.data.move_to_end(key)

    def __len__(self) -> int:
        return len(self.data)
