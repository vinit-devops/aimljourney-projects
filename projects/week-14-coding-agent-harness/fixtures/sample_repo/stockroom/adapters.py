"""Storage and output."""

from collections.abc import Iterable

from .domain import Item


class MemoryStock:
    def __init__(self, items: Iterable[Item] = ()) -> None:
        self._items = {item.sku: item for item in items}

    def get(self, sku: str) -> Item:
        return self._items[sku]

    def save(self, item: Item) -> None:
        self._items[item.sku] = item

    def items(self) -> list[Item]:
        return list(self._items.values())


def print_lines(lines: Iterable[str]) -> None:
    for line in lines:
        print(line)
