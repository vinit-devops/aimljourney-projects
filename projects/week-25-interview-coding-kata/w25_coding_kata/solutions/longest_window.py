"""Sliding window: the longest run of chat turns that fits in the context."""


def longest_window(tokens: list[int], limit: int) -> tuple[int, int]:
    """Half-open (start, end), earliest on a tie, (0, 0) if nothing fits. O(turns).

    `start` only moves forward, so each turn enters and leaves the window at most once.
    """
    best = (0, 0)
    start = total = 0
    for end, size in enumerate(tokens, 1):
        total += size
        while total > limit:
            total -= tokens[start]
            start += 1
        if end - start > best[1] - best[0]:
            best = (start, end)
    return best
