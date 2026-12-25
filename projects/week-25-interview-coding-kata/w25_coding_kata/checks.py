"""One check per problem. The same check judges starters, reference answers and wrong ones.

A check is a generator. It yields a description of each input just before using it, so that the
runner can name the input even when the solution crashes. It returns None, or what went wrong.
Inputs grow from tiny to small, which keeps the first counterexample readable.
"""

import random
import threading
import time
from collections.abc import Callable, Generator, Iterable, Iterator
from typing import Protocol

from . import oracles

Check = Generator[str, None, str | None]
Graph = dict[str, list[str]]
Job = tuple[str, int, int, int]
CASES = 300
RACE_ROUNDS = 10


class CacheLike(Protocol):
    """What a cache answer must offer."""

    def get(self, key: object) -> object | None: ...
    def put(self, key: object, value: object) -> None: ...
    def __len__(self) -> int: ...


class LimiterLike(Protocol):
    def allow(self, key: object) -> bool: ...


def random_graph(rng: random.Random, size: int) -> Graph:
    names = "abcdefgh"[: 1 + size % 8]
    return {n: rng.sample(names, rng.choice([0, 0, 1, 1, min(2, len(names))])) for n in names}


def check_build_order(solve: Callable[[Graph], list[str]]) -> Check:
    rng = random.Random(1)
    diamond = {"answer": ["rank", "rules"], "rank": ["load"], "rules": ["load"], "load": []}
    for graph in [{}, diamond, {"a": ["b"]}, *(random_graph(rng, n // 20) for n in range(CASES))]:
        yield f"needs={graph}"
        circular = oracles.has_cycle(graph)
        try:
            order = solve(graph)
        except ValueError:
            if circular:
                continue
            return "raised ValueError, but a valid order exists"
        if circular:
            return f"returned {order}, but the steps are circular"
        names = set(graph) | {n for wanted in graph.values() for n in wanted}
        if sorted(order) != sorted(names):
            return f"returned {order}, expected each of {sorted(names)} once"
        for name, wanted in graph.items():
            for other in wanted:
                if order.index(other) > order.index(name):
                    return f"{name} runs before {other}, which it needs"
    return None


def check_find_cycle(solve: Callable[[Graph], list[str] | None]) -> Check:
    rng = random.Random(2)
    chain = {str(n): [str(n + 1)] for n in range(5000)}
    diamond = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": []}
    graphs = [{}, {"a": ["a"]}, diamond, *(random_graph(rng, n // 20) for n in range(CASES))]
    for graph in [*graphs, chain]:
        yield "a chain of 5,000 agents" if graph is chain else f"calls={graph}"
        loop = solve(graph)
        if not loop:
            if oracles.has_cycle(graph):
                return "found nothing, but there is a loop"
            continue
        if not oracles.has_cycle(graph):
            return f"returned {loop}, but there is no loop"
        for name, following in zip(loop, [*loop[1:], loop[0]], strict=True):
            if following not in graph.get(name, []):
                return f"returned {loop}, but {name} never calls {following}"
    return None


class Counted:
    """An iterator that counts how many results were read, like calls to a remote shard."""

    def __init__(self, results: list[tuple[int, str]]) -> None:
        self.results, self.reads = results, 0

    def __iter__(self) -> Iterator[tuple[int, str]]:
        for result in self.results:
            self.reads += 1
            yield result


def check_merge_top_k(
    solve: Callable[[list[Iterable[tuple[int, str]]], int], list[tuple[int, str]]],
) -> Check:
    rng = random.Random(3)
    for number in range(CASES):
        documents = iter(rng.sample(range(100), 40))
        shards = [
            sorted(
                ((rng.randint(0, 9), f"d{next(documents):02}") for _ in range(rng.randint(0, 6))),
                key=lambda r: (-r[0], r[1]),
            )
            for _ in range(min(5, number // 20))
        ]
        k = rng.randint(0, 6)
        yield f"shards={shards}, k={k}"
        counted = [Counted(s) for s in shards]
        given: list[Iterable[tuple[int, str]]] = list(counted)
        expected = sorted((r for s in shards for r in s), key=lambda r: (-r[0], r[1]))[:k]
        if (actual := solve(given, k)) != expected:
            return f"returned {actual}, expected {expected}"
        if (reads := sum(c.reads for c in counted)) > k + len(shards):
            return f"read {reads} results, at most {k + len(shards)} needed"
    return None


def check_schedule(solve: Callable[[list[Job]], list[str]]) -> Check:
    rng = random.Random(4)
    for number in range(CASES):
        jobs = [
            (f"j{n}", rng.randint(1, 3), rng.randint(0, 12), rng.randint(1, 5))
            for n in range(min(8, number // 20))
        ]
        yield f"jobs={jobs}"
        if (actual := solve(list(jobs))) != (expected := oracles.run_worker(jobs)):
            return f"ran {actual}, expected {expected}"
    return None


def check_pack_context(solve: Callable[[list[tuple[int, int]], int], list[int]]) -> Check:
    rng = random.Random(5)
    small = [
        ([(rng.randint(1, 9), rng.randint(1, 9)) for _ in range(n // 30)], rng.randint(0, 20))
        for n in range(CASES)
    ]
    large = ([(rng.randint(20, 90), rng.randint(1, 50)) for _ in range(120)], 1500)
    for passages, budget in [*small, large]:
        big = len(passages) > 20
        yield "120 passages, budget 1,500" if big else f"passages={passages}, budget={budget}"
        chosen = solve(list(passages), budget)
        if len(set(chosen)) != len(chosen):
            return f"returned {chosen}, which repeats a passage"
        if (used := sum(passages[i][0] for i in chosen)) > budget:
            return f"used {used} tokens of {budget}"
        value = sum(passages[i][1] for i in chosen)
        if not big and value != (best := oracles.best_value(passages, budget)):
            return f"value {value}, the best is {best}"
    return None


def check_edit_script(
    solve: Callable[[list[str], list[str]], list[tuple[str, str]]],
) -> Check:
    rng = random.Random(6)
    for number in range(CASES):
        old = [rng.choice("abc") for _ in range(rng.randint(0, number // 30))]
        new = [rng.choice("abc") for _ in range(rng.randint(0, number // 30))]
        yield f"old={old}, new={new}"
        steps = solve(list(old), list(new))
        if [w for kind, w in steps if kind != "add"] != old:
            return "the kept and removed words are not the old text"
        if [w for kind, w in steps if kind != "remove"] != new:
            return "the kept and added words are not the new text"
        changes = sum(kind != "keep" for kind, _ in steps)
        if changes != (best := oracles.fewest_changes(tuple(old), tuple(new))):
            return f"{changes} changes where {best} would do"
    return None


def check_longest_window(solve: Callable[[list[int], int], tuple[int, int]]) -> Check:
    rng = random.Random(7)
    for number in range(CASES):
        tokens = [rng.randint(1, 9) for _ in range(number // 25)]
        limit = rng.randint(0, 25)
        yield f"tokens={tokens}, limit={limit}"
        if (actual := solve(list(tokens), limit)) != (
            expected := oracles.longest_run(tokens, limit)
        ):
            return f"returned {actual}, expected {expected}"
    return None


class Clock:
    """Time that moves only when a check says so."""

    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


class SlowKey:
    """A dict key that pauses whenever it is hashed, so other threads run at that moment.

    Python threads rarely switch between two lines that sit next to each other. This makes the
    unlucky switch likely instead of a once-a-month surprise. It can show a race. It can't
    prove that there is none.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    def __hash__(self) -> int:
        time.sleep(0.001)
        return hash(self.name)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SlowKey) and other.name == self.name


def in_threads(work: Callable[[int], None], count: int = 8) -> list[str]:
    """Start all threads at the same moment and collect any exceptions they raise."""
    barrier, errors = threading.Barrier(count), []

    def run(number: int) -> None:
        barrier.wait()
        try:
            work(number)
        except Exception as exc:
            errors.append(f"{type(exc).__name__} in a thread")

    threads = [threading.Thread(target=run, args=(n,), daemon=True) for n in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return errors


def check_ttl_cache(cache_class: Callable[..., CacheLike]) -> Check:
    rng = random.Random(8)
    for number in range(CASES):
        capacity, ttl = rng.randint(1, 3), rng.randint(2, 8)
        clock, model = Clock(), oracles.SlowCache(capacity, ttl)
        cache = cache_class(capacity, ttl, clock)
        history: list[str] = []
        for value in range(3 + number // 15):
            clock.now += rng.choice([0, 1, 1, 3])
            key, write = rng.choice("abcd"), rng.random() < 0.5
            history.append(f"t{clock.now} {'put' if write else 'get'} {key}")
            yield f"capacity={capacity}, ttl={ttl}: {', '.join(history)}"
            expected = model.step(clock.now, key, value if write else None)
            actual = cache.put(key, value) if write else cache.get(key)
            if actual != expected:
                return f"the last step returned {actual}, expected {expected}"
            if len(cache) > capacity:
                return f"holds {len(cache)} entries, capacity is {capacity}"
    yield "8 threads each put a different key, capacity=2"
    for _ in range(RACE_ROUNDS):
        shared = cache_class(2, 100, lambda: 0)
        errors = in_threads(lambda n, c=shared: c.put(SlowKey(f"k{n}"), n))
        if errors or len(shared) > 2:
            return "more than 2 entries or an exception, so threads overlapped"
    return None


def check_rate_limiter(limiter_class: Callable[..., LimiterLike]) -> Check:
    rng = random.Random(9)
    for number in range(CASES):
        rate, burst, clock = rng.randint(1, 3), rng.randint(1, 5), Clock()
        limiter = limiter_class(rate, burst, clock)
        models = {key: oracles.SlowLimiter(rate, burst) for key in "ab"}
        history: list[str] = []
        for _ in range(4 + number // 12):
            clock.now += rng.choice([0, 0, 0, 1, 2])
            key = rng.choice("aab")
            history.append(f"t{clock.now} {key}")
            yield f"rate={rate}, burst={burst}: {', '.join(history)}"
            if (actual := limiter.allow(key)) != (expected := models[key].allow(clock.now)):
                return f"the last request got {actual}, expected {expected}"
    yield "8 threads ask once for the same key, burst=3, clock stopped"
    for _ in range(RACE_ROUNDS):
        shared = limiter_class(1, 3, lambda: 0)
        granted: list[bool] = []
        errors = in_threads(
            lambda _, s=shared, g=granted: g.append(bool(s.allow(SlowKey("tenant"))))
        )
        if errors or sum(granted) != 3:
            return "did not allow exactly 3, so threads overlapped"
    return None
