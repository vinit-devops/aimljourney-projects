"""Wrong on purpose: compares word 1 with word 1, so one insertion rewrites the rest."""

from itertools import zip_longest


def edit_script(old: list[str], new: list[str]) -> list[tuple[str, str]]:
    steps = []
    for before, after in zip_longest(old, new):
        if before == after:
            steps.append(("keep", before))
            continue
        if before is not None:
            steps.append(("remove", before))
        if after is not None:
            steps.append(("add", after))
    return steps
