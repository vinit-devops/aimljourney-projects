"""Wrong on purpose: takes the best value per token first, which can leave a gap."""


def pack_context(passages: list[tuple[int, int]], budget: int) -> list[int]:
    chosen = []
    ranked = sorted(range(len(passages)), key=lambda i: -passages[i][1] / passages[i][0])
    for number in ranked:
        if passages[number][0] <= budget:
            chosen.append(number)
            budget -= passages[number][0]
    return sorted(chosen)
