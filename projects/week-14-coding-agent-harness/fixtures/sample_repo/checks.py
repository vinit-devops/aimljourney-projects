"""The project's own checks. Run with: python -m unittest checks"""

import unittest

from stockroom.adapters import MemoryStock
from stockroom.domain import (
    Item,
    box_sizes,
    line_total,
    needs_reorder,
    normalise_sku,
    parse_quantity,
)
from stockroom.services import OutOfStock, reorder_list, reserve, stock_value, transfer


class Checks(unittest.TestCase):
    def setUp(self) -> None:
        self.stock = MemoryStock([Item("A-1", 10, 500, 3), Item("B-2", 2, 250, 5)])

    def test_domain(self) -> None:
        self.assertEqual(line_total(500, 2, 10), 900)
        self.assertEqual(box_sizes(10, 5), [5, 5])
        self.assertEqual(parse_quantity(" 12 "), 12)
        self.assertEqual(normalise_sku(" a 1 "), "A-1")
        self.assertTrue(needs_reorder(Item("B-2", 2, 250, 5)))

    def test_services(self) -> None:
        self.assertEqual(reserve(self.stock, "a-1", 4).quantity, 6)
        with self.assertRaises(OutOfStock):
            reserve(self.stock, "A-1", 7)
        self.assertEqual(reorder_list(self.stock.items()), ["B-2"])
        self.assertEqual(stock_value(self.stock.items()), 3500)

    def test_transfer(self) -> None:
        transfer(self.stock, "A-1", "B-2", 3)
        self.assertEqual([i.quantity for i in self.stock.items()], [7, 5])
