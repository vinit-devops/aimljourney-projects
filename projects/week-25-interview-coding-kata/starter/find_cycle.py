"""Graph: name one loop of agents that hand work to each other forever."""


def find_cycle(calls: dict[str, list[str]]) -> list[str] | None:
    """Return the agents of one loop in calling order, or None if there is no loop.

    For a -> b -> c -> b the answer is ["b", "c"] or ["c", "b"]. An agent that calls itself
    is a loop of one. Expect chains 5,000 agents long."""
    raise NotImplementedError
