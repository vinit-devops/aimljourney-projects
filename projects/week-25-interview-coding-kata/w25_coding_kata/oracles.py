"""Slow, obvious answers. They are what the fast solutions are compared with."""

from functools import cache
from itertools import combinations


def has_cycle(graph: dict[str, list[str]]) -> bool:
    """Remove anything that points at nothing left. Whatever survives is in or behind a loop."""
    left = {k: set(v) for k, v in graph.items()}
    for wanted in graph.values():
        for name in wanted:
            left.setdefault(name, set())
    while done := {k for k, v in left.items() if not v}:
        left = {k: v - done for k, v in left.items() if k not in done}
    return bool(left)


def best_value(passages: list[tuple[int, int]], budget: int) -> int:
    best = 0
    for size in range(len(passages) + 1):
        for group in combinations(passages, size):
            if sum(tokens for tokens, _ in group) <= budget:
                best = max(best, sum(value for _, value in group))
    return best


def fewest_changes(old: tuple[str, ...], new: tuple[str, ...]) -> int:
    @cache
    def distance(i: int, j: int) -> int:
        if i == len(old) or j == len(new):
            return len(old) - i + len(new) - j
        options = [1 + distance(i + 1, j), 1 + distance(i, j + 1)]
        if old[i] == new[j]:
            options.append(distance(i + 1, j + 1))
        return min(options)

    return distance(0, 0)


def longest_run(tokens: list[int], limit: int) -> tuple[int, int]:
    best = (0, 0)
    for start in range(len(tokens)):
        for end in range(start + 1, len(tokens) + 1):
            if sum(tokens[start:end]) <= limit and end - start > best[1] - best[0]:
                best = (start, end)
    return best


def run_worker(jobs: list[tuple[str, int, int, int]]) -> list[str]:
    left, now, order = list(jobs), 0, []
    while left:
        arrived = [j for j in left if j[2] <= now]
        if not arrived:
            now += 1
            continue
        job = min(arrived, key=lambda j: (-j[1], j[2], j[0]))
        left.remove(job)
        order.append(job[0])
        now += job[3]
    return order


class SlowCache:
    """A list from least to most recently used."""

    def __init__(self, capacity: int, ttl: int) -> None:
        self.capacity, self.ttl = capacity, ttl
        self.rows: list[tuple[str, int, int]] = []

    def step(self, now: int, key: str, value: int | None) -> int | None:
        """A put when value is given, otherwise a get."""
        self.rows = [r for r in self.rows if now - r[2] < self.ttl]
        found = next((r for r in self.rows if r[0] == key), None)
        self.rows = [r for r in self.rows if r[0] != key]
        if value is not None:
            self.rows = [*self.rows, (key, value, now)][-self.capacity :]
        elif found:
            self.rows.append(found)
        return found[1] if found and value is None else None


class SlowLimiter:
    """Refills one second at a time."""

    def __init__(self, rate: int, burst: int) -> None:
        self.rate, self.burst = rate, burst
        self.level, self.now = burst, 0

    def allow(self, now: int) -> bool:
        while self.now < now:
            self.now += 1
            self.level = min(self.burst, self.level + self.rate)
        self.level -= (allowed := self.level >= 1)
        return allowed
