"""How long a plan takes: with unlimited workers, and with the few you actually have."""

import heapq
import itertools
from collections.abc import Callable, Mapping
from typing import NamedTuple

from .order import topological_order
from .plan import Plan, PlanError, Steps

# A strategy turns a plan into a priority per task. The highest priority starts first.
Strategy = Callable[[Plan], Mapping[str, int]]


class CriticalPath(NamedTuple):
    minutes: int
    tasks: list[str]


class Slot(NamedTuple):
    start: int
    end: int
    worker: int
    task: str


class Schedule(NamedTuple):
    minutes: int
    slots: list[Slot]


def remaining_minutes(plan: Plan, steps: Steps | None = None) -> dict[str, int]:
    """For each task, the longest chain of work from its start to the end of the plan."""
    steps = steps or Steps()
    longest: dict[str, int] = {}
    for task in reversed(topological_order(plan, steps)):
        steps.add(1 + len(plan.unlocks[task]))
        tail = max((longest[t] for t in plan.unlocks[task]), default=0)
        longest[task] = plan.minutes[task] + tail
    return longest


def critical_path(plan: Plan, steps: Steps | None = None) -> CriticalPath:
    longest = remaining_minutes(plan, steps)
    if not longest:
        return CriticalPath(0, [])
    # The longest chain always starts at a task without needs, because durations are positive.
    task: str | None = max(longest, key=lambda t: longest[t])
    total, path = longest[task], []
    while task:
        path.append(task)
        task = max(plan.unlocks[task], key=lambda t: longest[t], default=None)
    return CriticalPath(total, path)


def longest_chain_first(plan: Plan) -> Mapping[str, int]:
    return remaining_minutes(plan)


def longest_task_first(plan: Plan) -> Mapping[str, int]:
    return plan.minutes


def shortest_task_first(plan: Plan) -> Mapping[str, int]:
    return {task: -minutes for task, minutes in plan.minutes.items()}


STRATEGIES: dict[str, Strategy] = {
    "longest-chain": longest_chain_first,
    "longest-task": longest_task_first,
    "shortest-task": shortest_task_first,
}


def schedule(
    plan: Plan, workers: int, strategy: Strategy = longest_chain_first, steps: Steps | None = None
) -> Schedule:
    """Never leave a worker idle while a task is ready. Good, but not always the best possible."""
    if workers < 1:
        raise PlanError("at least one worker is needed")
    steps = steps or Steps()
    topological_order(plan)  # Reports a cycle before anything starts.
    priority = strategy(plan)
    waiting = {task: len(needs) for task, needs in plan.needs.items()}
    ready = [(-priority[t], t) for t, count in waiting.items() if count == 0]
    heapq.heapify(ready)
    idle = list(range(1, workers + 1))
    running: list[tuple[int, int, str]] = []
    slots: list[Slot] = []
    now = 0
    while ready or running:
        while ready and idle:
            _, task = heapq.heappop(ready)
            worker = heapq.heappop(idle)
            end = now + plan.minutes[task]
            heapq.heappush(running, (end, worker, task))
            slots.append(Slot(now, end, worker, task))
            steps.add()
        now = running[0][0]
        # Finish everything that ends now before choosing again, or a better task is missed.
        while running and running[0][0] == now:
            _, worker, done = heapq.heappop(running)
            heapq.heappush(idle, worker)
            for following in plan.unlocks[done]:
                steps.add()
                waiting[following] -= 1
                if waiting[following] == 0:
                    heapq.heappush(ready, (-priority[following], following))
    return Schedule(now, slots)


def best_schedule(plan: Plan, workers: int) -> Schedule:
    """Try every priority order. The number of orders is n factorial, so eight tasks at most.

    With precedence only and no switching cost, some priority order always gives an optimum.
    """
    if len(plan.minutes) > 8:
        raise PlanError("exhaustive search is limited to 8 tasks")
    results = (
        schedule(plan, workers, lambda _, order=order: {t: -i for i, t in enumerate(order)})
        for order in itertools.permutations(plan.minutes)
    )
    return min(results, key=lambda s: s.minutes)
