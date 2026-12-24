"""Generated plans, to check that counted work grows the way the theory says."""

import random
from typing import NamedTuple

from .order import checkpoints, rescanning_order, topological_order
from .plan import Plan, PlanBuilder, Steps
from .route import Link, cheapest_route
from .schedule import critical_path


class Work(NamedTuple):
    tasks: int
    size: int
    order: int
    rescan: int
    critical: int
    checkpoints: int


def layered_plan(tasks: int, seed: int = 11) -> Plan:
    """Each task needs up to three of the ten before it. Added in a shuffled order."""
    rng = random.Random(seed)
    rows = [
        (f"t{n:05}", rng.randint(1, 9), [f"t{m:05}" for m in _sample(rng, n)]) for n in range(tasks)
    ]
    rng.shuffle(rows)
    builder = PlanBuilder()
    for row in rows:
        builder.task(*row)
    return builder.build()


def _sample(rng: random.Random, n: int) -> list[int]:
    earlier = range(max(0, n - 10), n)
    return rng.sample(earlier, min(len(earlier), rng.randint(1, 3)))


def measure(tasks: int) -> Work:
    plan = layered_plan(tasks)
    counters = [Steps() for _ in range(4)]
    topological_order(plan, counters[0])
    rescanning_order(plan, counters[1])
    critical_path(plan, counters[2])
    checkpoints(plan, "t00000", f"t{tasks - 1:05}", counters[3])
    return Work(tasks, plan.size, *(c.count for c in counters))


def ladder(rungs: int) -> list[Link]:
    """At each rung, one way is cheap and slow and the other dear and fast. Every mix is useful."""
    links = []
    for n in range(rungs):
        links.append(Link(f"s{n}", f"s{n + 1}", 0, 2**n))
        links.append(Link(f"s{n}", f"s{n + 1}", 2**n, 0))
    # The last link uses up the whole time limit, so only the dearest route of all fits.
    links.append(Link(f"s{rungs}", "goal", 0, 2**rungs))
    return links


def ladder_work(rungs: int) -> int:
    steps = Steps()
    cheapest_route(ladder(rungs), "s0", "goal", max_ms=2**rungs, steps=steps)
    return steps.count
