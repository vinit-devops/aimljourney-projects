"""Sliding window: the longest run of chat turns that fits in the context."""


def longest_window(tokens: list[int], limit: int) -> tuple[int, int]:
    """Return (start, end), end not included, of the longest run with sum <= limit.

    Sizes are positive. Take the earliest on a tie and (0, 0) if nothing fits. Aim for O(n)."""
    raise NotImplementedError
