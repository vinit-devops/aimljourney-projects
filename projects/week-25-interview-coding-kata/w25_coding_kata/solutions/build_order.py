"""Graph: order pipeline steps so that every step runs after the ones it needs."""

from collections import deque


def build_order(needs: dict[str, list[str]]) -> list[str]:
    """Kahn's algorithm, O(steps + dependencies). Raises ValueError if there is a cycle."""
    names = set(needs) | {n for wanted in needs.values() for n in wanted}
    waiting = {name: len(set(needs.get(name, []))) for name in names}
    unlocks: dict[str, list[str]] = {name: [] for name in names}
    for name, wanted in needs.items():
        for other in set(wanted):
            unlocks[other].append(name)
    ready = deque(sorted(name for name, count in waiting.items() if count == 0))
    order = []
    while ready:
        name = ready.popleft()
        order.append(name)
        for follower in unlocks[name]:
            waiting[follower] -= 1
            if waiting[follower] == 0:
                ready.append(follower)
    if len(order) < len(names):  # everything left waits for something else that is left
        raise ValueError("the steps depend on each other in a circle")
    return order
