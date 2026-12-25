"""Heap: decide which request one model worker runs next."""

Job = tuple[str, int, int, int]


def schedule(jobs: list[Job]) -> list[str]:
    """Return job names in the order one worker runs them.

    A job is (name, priority, arrives_at, runs_for). When the worker is free it takes the
    highest priority job that has arrived, then the earliest arrival, then the name. A running
    job is never interrupted. If nothing has arrived, the worker waits."""
    raise NotImplementedError
