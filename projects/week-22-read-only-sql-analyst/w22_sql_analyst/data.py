"""Build a synthetic shop database for two tenants. Every name and address is invented."""

import random
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

TENANTS = ("harbor", "summit")
CITIES = ("Lisbon", "Utrecht", "Graz", "Turku")
CATEGORIES = ("kitchen", "garden", "office")
SHIPPING_CENTS = 490
SCHEMA = """
CREATE TABLE raw_customers (id INTEGER PRIMARY KEY, tenant TEXT, name TEXT, city TEXT,
  segment TEXT, signed_up TEXT, email TEXT);
CREATE TABLE raw_products (id INTEGER PRIMARY KEY, name TEXT, category TEXT);
CREATE TABLE raw_orders (id INTEGER PRIMARY KEY, tenant TEXT, customer_id INTEGER,
  ordered_on TEXT, status TEXT, total_cents INTEGER);
CREATE TABLE raw_order_items (id INTEGER PRIMARY KEY, tenant TEXT, order_id INTEGER,
  product_id INTEGER, quantity INTEGER, unit_cents INTEGER);
"""


def build_database(path: Path, seed: int) -> None:
    rng = random.Random(seed)
    prices = {number: rng.randrange(500, 9000, 50) for number in range(1, 19)}
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.executemany(
            "INSERT INTO raw_products VALUES (?, ?, ?)",
            [(n, f"Product {n:02}", CATEGORIES[n % 3]) for n in prices],
        )
        order_id = 0
        for tenant_number, tenant in enumerate(TENANTS):
            customers = range(tenant_number * 100 + 1, tenant_number * 100 + 41)
            for number in customers:
                name = f"Customer {number:03}"
                email = f"{rng.choice('abcdef')}{number}@example.com"
                segment = "business" if rng.random() < 0.3 else "private"
                joined = date(2024, 1, 1) + timedelta(days=rng.randrange(365))
                db.execute(
                    "INSERT INTO raw_customers VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (number, tenant, name, rng.choice(CITIES), segment, str(joined), email),
                )
            for _ in range(160):
                order_id += 1
                # The last few customers and products are never drawn, so "never" has answers.
                items = [
                    (tenant, order_id, product, rng.randint(1, 4), prices[product])
                    for product in rng.sample(range(1, 17), rng.randint(1, 4))
                ]
                db.executemany(
                    "INSERT INTO raw_order_items (tenant, order_id, product_id, quantity,"
                    " unit_cents) VALUES (?, ?, ?, ?, ?)",
                    items,
                )
                total = sum(quantity * cents for *_, quantity, cents in items) + SHIPPING_CENTS
                day = date(2025, 1, 1) + timedelta(days=rng.randrange(365))
                status = rng.choices(["paid", "refunded", "cancelled"], [80, 8, 12])[0]
                customer = rng.choice(customers[:-5])
                db.execute(
                    "INSERT INTO raw_orders VALUES (?, ?, ?, ?, ?, ?)",
                    (order_id, tenant, customer, str(day), status, total),
                )
