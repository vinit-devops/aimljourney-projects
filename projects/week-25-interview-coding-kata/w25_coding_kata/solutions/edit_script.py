"""Dynamic programming: the shortest diff between two versions of a prompt."""


def edit_script(old: list[str], new: list[str]) -> list[tuple[str, str]]:
    """Steps ("keep" | "remove" | "add", word) turning old into new. O(len(old) * len(new)).

    `cost[i][j]` is the fewest changes needed to turn old[i:] into new[j:].
    """
    rows, columns = len(old), len(new)
    cost = [[0] * (columns + 1) for _ in range(rows + 1)]
    for i in range(rows, -1, -1):
        for j in range(columns, -1, -1):
            if i == rows or j == columns:
                cost[i][j] = (rows - i) + (columns - j)
            elif old[i] == new[j]:
                cost[i][j] = cost[i + 1][j + 1]
            else:
                cost[i][j] = 1 + min(cost[i + 1][j], cost[i][j + 1])
    steps = []
    i = j = 0
    while i < rows or j < columns:
        if i < rows and j < columns and old[i] == new[j]:
            steps.append(("keep", old[i]))
            i, j = i + 1, j + 1
        elif j == columns or (i < rows and cost[i + 1][j] <= cost[i][j + 1]):
            steps.append(("remove", old[i]))
            i += 1
        else:
            steps.append(("add", new[j]))
            j += 1
    return steps
