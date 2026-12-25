"""Dynamic programming: choose passages worth the most within a token budget."""


def pack_context(passages: list[tuple[int, int]], budget: int) -> list[int]:
    """0/1 knapsack over (tokens, value). O(passages * budget) time and memory.

    Returns the positions of the chosen passages. `best[i][b]` is the most value available
    from the first i passages within b tokens.
    """
    best = [[0] * (budget + 1)]
    for tokens, value in passages:
        above = best[-1]
        best.append(
            [
                max(above[b], above[b - tokens] + value) if tokens <= b else above[b]
                for b in range(budget + 1)
            ]
        )
    chosen, left = [], budget
    for number in range(len(passages), 0, -1):
        if best[number][left] != best[number - 1][left]:  # this passage made the difference
            chosen.append(number - 1)
            left -= passages[number - 1][0]
    return chosen[::-1]
