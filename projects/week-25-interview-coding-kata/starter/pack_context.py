"""Dynamic programming: choose passages worth the most within a token budget."""


def pack_context(passages: list[tuple[int, int]], budget: int) -> list[int]:
    """Return positions of the passages with the highest total value within the budget.

    A passage is (tokens, value), both positive. Use each at most once.
    Aim for O(passages * budget)."""
    raise NotImplementedError
