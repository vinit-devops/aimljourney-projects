"""Graph: name one loop of agents that hand work to each other forever."""


def find_cycle(calls: dict[str, list[str]]) -> list[str] | None:
    """Depth-first search with an explicit stack, O(agents + calls).

    An agent is on the current path, finished, or unseen. Only meeting one that is still on
    the path proves a cycle. Meeting a finished one just means two routes lead there.
    """
    finished: set[str] = set()
    for start in calls:
        if start in finished:
            continue
        path = [start]
        on_path = {start}
        choices = [iter(calls.get(start, []))]  # a list, so 10,000 levels don't hit recursion
        while path:
            following = next(choices[-1], None)
            if following is None:
                finished.add(path[-1])
                on_path.remove(path.pop())
                choices.pop()
            elif following in on_path:
                return path[path.index(following) :]
            elif following not in finished:
                path.append(following)
                on_path.add(following)
                choices.append(iter(calls.get(following, [])))
    return None
