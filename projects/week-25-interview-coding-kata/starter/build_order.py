"""Graph: order pipeline steps so that every step runs after the ones it needs."""


def build_order(needs: dict[str, list[str]]) -> list[str]:
    """Order the steps so each one runs after everything in needs[step].

    A name that only appears inside a list is a step with no needs. Any valid order counts.
    Raise ValueError if the steps depend on each other in a circle.
    Aim for O(steps + dependencies)."""
    raise NotImplementedError
