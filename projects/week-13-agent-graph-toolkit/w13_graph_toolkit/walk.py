"""One depth-first walk, reused by several visitors.

The walk knows how to move. A visitor knows what the movement means. The walk keeps its own stack,
because a chain of a few thousand tasks would exceed Python's recursion limit.
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence

from .plan import Plan, Steps


class Visitor:
    """Override only what you need."""

    def discover(self, task: str) -> None:
        """First time the walk reaches this task."""

    def back_edge(self, task: str, ancestor: str) -> None:
        """An edge back to a task that is still open, which means there is a cycle."""

    def finish(self, task: str) -> None:
        """Everything reachable from this task has been finished."""


def walk(
    links: Mapping[str, Sequence[str]],
    starts: Iterable[str],
    visitor: Visitor,
    steps: Steps | None = None,
) -> None:
    steps = steps or Steps()
    is_open: dict[str, bool] = {}
    for start in starts:
        if start in is_open:
            continue
        stack: list[tuple[str, Iterator[str]]] = [(start, iter(links[start]))]
        is_open[start] = True
        steps.add()
        visitor.discover(start)
        while stack:
            task, remaining = stack[-1]
            following = next(remaining, None)
            if following is None:
                stack.pop()
                is_open[task] = False
                visitor.finish(task)
                continue
            steps.add()
            if following not in is_open:
                is_open[following] = True
                steps.add()
                visitor.discover(following)
                stack.append((following, iter(links[following])))
            elif is_open[following]:
                visitor.back_edge(task, following)


class CycleFinder(Visitor):
    def __init__(self) -> None:
        self._path: list[str] = []
        self.cycle: list[str] | None = None

    def discover(self, task: str) -> None:
        self._path.append(task)

    def finish(self, task: str) -> None:
        self._path.pop()

    def back_edge(self, task: str, ancestor: str) -> None:
        if self.cycle is None:
            self.cycle = [*self._path[self._path.index(ancestor) :], ancestor]


class Reached(Visitor):
    def __init__(self) -> None:
        self.tasks: list[str] = []

    def discover(self, task: str) -> None:
        self.tasks.append(task)


def blast_radius(plan: Plan, failed: str, steps: Steps | None = None) -> list[str]:
    """Every task that cannot run if this one fails, directly or further along."""
    visitor = Reached()
    walk(plan.unlocks, [plan.require(failed)], visitor, steps)
    return sorted(visitor.tasks[1:])


def upstream(plan: Plan, task: str, steps: Steps | None = None) -> list[str]:
    """Every task whose output could have influenced this one."""
    visitor = Reached()
    walk(plan.needs, [plan.require(task)], visitor, steps)
    return sorted(visitor.tasks[1:])
