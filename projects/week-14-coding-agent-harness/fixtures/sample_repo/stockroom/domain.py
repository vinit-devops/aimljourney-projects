"""Calculations and rules. No storage, no printing."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    sku: str
    quantity: int
    price_cents: int
    reorder_at: int


def line_total(price_cents: int, quantity: int, discount_percent: int = 0) -> int:
    return price_cents * quantity * (100 - discount_percent) // 100


def needs_reorder(item: Item) -> bool:
    return item.quantity <= item.reorder_at


def normalise_sku(text: str) -> str:
    return "-".join(text.upper().split())


def box_sizes(quantity: int, box_size: int) -> list[int]:
    full, rest = divmod(quantity, box_size)
    return [box_size] * full + ([rest] if rest else [])


def parse_quantity(text: str) -> int:
    return int(text.strip().replace(",", ""))
