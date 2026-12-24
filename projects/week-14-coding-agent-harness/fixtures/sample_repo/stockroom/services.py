"""Use cases. Storage arrives as an argument."""

from collections.abc import Iterable
from dataclasses import replace
from typing import Protocol

from .domain import Item, line_total, needs_reorder, normalise_sku


class OutOfStock(Exception):
    pass


class Stock(Protocol):
    def get(self, sku: str) -> Item: ...

    def save(self, item: Item) -> None: ...


def reserve(stock: Stock, sku: str, quantity: int) -> Item:
    item = stock.get(normalise_sku(sku))
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    if quantity > item.quantity:
        raise OutOfStock(sku)
    updated = replace(item, quantity=item.quantity - quantity)
    stock.save(updated)
    return updated


def transfer(stock: Stock, source: str, target: str, quantity: int) -> None:
    receiver = stock.get(normalise_sku(target))
    reserve(stock, source, quantity)
    stock.save(replace(receiver, quantity=receiver.quantity + quantity))


def reorder_list(items: Iterable[Item]) -> list[str]:
    return sorted({item.sku for item in items if needs_reorder(item)})


def stock_value(items: Iterable[Item]) -> int:
    return sum(line_total(item.price_cents, max(item.quantity, 0)) for item in items)


def low_stock_lines(items: Iterable[Item]) -> list[str]:
    return [f"{item.sku}: {item.quantity} left" for item in items if needs_reorder(item)]
