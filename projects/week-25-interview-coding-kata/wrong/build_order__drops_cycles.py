"""Wrong on purpose: returns the steps it could order and says nothing about the rest."""


def build_order(needs: dict[str, list[str]]) -> list[str]:
    names = set(needs) | {n for wanted in needs.values() for n in wanted}
    order: list[str] = []
    while ready := [n for n in sorted(names) if set(needs.get(n, [])) <= set(order)]:
        order += ready
        names -= set(ready)
    return order
