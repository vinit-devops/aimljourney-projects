"""Wrong on purpose: refuses a window that fills the limit exactly."""


def longest_window(tokens: list[int], limit: int) -> tuple[int, int]:
    best = (0, 0)
    start = total = 0
    for end, size in enumerate(tokens, 1):
        total += size
        while start < end and total >= limit:
            total -= tokens[start]
            start += 1
        if end - start > best[1] - best[0]:
            best = (start, end)
    return best
