"""Orders and checkpoints: what must come first, and where every route comes together."""

from collections import deque

from .plan import Plan, PlanError, Steps
from .walk import CycleFinder, blast_radius, upstream, walk


class CycleError(PlanError):
    def __init__(self, cycle: list[str]) -> None:
        super().__init__("these tasks wait for each other: " + " -> ".join(cycle))
        self.cycle = cycle


def topological_order(plan: Plan, steps: Steps | None = None) -> list[str]:
    """Kahn's algorithm: repeatedly take a task whose needs are all done."""
    steps = steps or Steps()
    waiting = {task: len(needs) for task, needs in plan.needs.items()}
    ready = deque(task for task, count in waiting.items() if count == 0)
    order: list[str] = []
    while ready:
        task = ready.popleft()
        steps.add()
        order.append(task)
        for following in plan.unlocks[task]:
            steps.add()
            waiting[following] -= 1
            if waiting[following] == 0:
                ready.append(following)
    if len(order) < len(plan.minutes):
        # Some stuck tasks are only downstream of a cycle. The finder names the cycle itself.
        finder = CycleFinder()
        walk(plan.unlocks, [t for t, n in waiting.items() if n], finder, steps)
        raise CycleError(finder.cycle or [])
    return order


def rescanning_order(plan: Plan, steps: Steps | None = None) -> list[str]:
    """The obvious version: scan the whole plan again after every task. Kept for comparison."""
    steps = steps or Steps()
    order: list[str] = []
    done: set[str] = set()
    while len(done) < len(plan.minutes):
        for task, needs in plan.needs.items():
            steps.add(1 + len(needs))
            if task not in done and done.issuperset(needs):
                order.append(task)
                done.add(task)
                break
        else:
            raise PlanError("no task can start")
    return order


def checkpoints(plan: Plan, start: str, goal: str, steps: Steps | None = None) -> list[str]:
    """Tasks on every route from start to goal. A review placed there cannot be bypassed.

    Keep only tasks on some route, in topological order. A task can be avoided exactly when some
    edge jumps over its position, so one pass that tracks the longest jump is enough.
    """
    steps = steps or Steps()
    order = topological_order(plan, steps)
    after = {start, *blast_radius(plan, start, steps)}
    before = {goal, *upstream(plan, goal, steps)}
    if goal not in after:
        return []
    route = [task for task in order if task in after and task in before]
    position = {task: index for index, task in enumerate(route)}
    found: list[str] = []
    furthest = 0
    for index, task in enumerate(route):
        steps.add()
        if furthest <= index:
            found.append(task)
        for following in plan.unlocks[task]:
            steps.add()
            furthest = max(furthest, position.get(following, 0))
    return found
