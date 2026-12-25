"""Wrong on purpose: treats any agent seen twice as a loop, so a diamond looks circular."""


def find_cycle(calls: dict[str, list[str]]) -> list[str] | None:
    for start in calls:
        seen = [start]
        waiting = list(calls[start])
        while waiting:
            following = waiting.pop()
            if following in seen:
                return seen[seen.index(following) :]
            seen.append(following)
            waiting += calls.get(following, [])
    return None
