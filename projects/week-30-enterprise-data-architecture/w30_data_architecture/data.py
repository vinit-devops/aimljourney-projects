"""The source of truth: a support desk in SQLite, filled with invented tickets."""

import random
import sqlite3
from pathlib import Path

TENANTS = {"acme": 3000, "birch": 900, "cedar": 100}  # one big customer, one small one
SCHEMA = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, name TEXT NOT NULL,
  email TEXT NOT NULL, legal_hold INTEGER NOT NULL DEFAULT 0);
CREATE TABLE tickets (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES customers (id), subject TEXT NOT NULL,
  body TEXT NOT NULL, status TEXT NOT NULL, priority TEXT NOT NULL, created_day INTEGER NOT NULL,
  closed_day INTEGER, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE comments (id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets (id),
  body TEXT NOT NULL);
-- The change log carries ids, never text. Text in here would be one more place to delete from.
CREATE TABLE changes (seq INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL);
CREATE TRIGGER ticket_added AFTER INSERT ON tickets
  BEGIN INSERT INTO changes (ticket_id) VALUES (new.id); END;
CREATE TRIGGER ticket_edited AFTER UPDATE OF subject, body, status ON tickets
  BEGIN INSERT INTO changes (ticket_id) VALUES (new.id); END;
CREATE TRIGGER ticket_removed AFTER DELETE ON tickets
  BEGIN INSERT INTO changes (ticket_id) VALUES (old.id); END;
"""
PROBLEMS = [
    ("Invoice shows the wrong tax", "The invoice adds tax twice for the annual plan."),
    ("Cannot sign in after reset", "The password reset link says it has expired."),
    ("Export stops half way", "The spreadsheet export ends after some rows."),
    ("Payment card declined", "The bank approved the payment but the page shows declined."),
    ("Slow dashboard on Mondays", "Charts take a minute to load every Monday morning."),
    ("Two factor code never arrives", "The login code by text message does not arrive."),
    ("Refund not received", "The refund was confirmed but the money is missing."),
    ("Calendar sync duplicates events", "Each meeting appears twice after the calendar sync."),
]
PLACES = "Lisbon Oslo Quito Hanoi Turin Bergen Accra Lima".split()
NAMES = "Ana Bo Chidi Dana Emre Farah Goran Hana".split()
TODAY = 1000  # days, so nothing here depends on the real calendar


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    # Overwrite deleted content with zeros instead of leaving it in free pages.
    db.execute("PRAGMA secure_delete = ON")
    return db


def create(path: Path, sizes: dict[str, int] | None = None, seed: int = 30) -> sqlite3.Connection:
    rng, db = random.Random(seed), connect(path)
    db.executescript(SCHEMA)
    customers, tickets, comments = [], [], []
    for tenant, size in (sizes or TENANTS).items():
        first = len(customers) + 1
        for n in range(max(1, size // 10)):
            name = f"{NAMES[n % 8]} {tenant.title()}{n}"
            email = f"{name.replace(' ', '.').lower()}@example.com"
            customers.append((first + n, tenant, name, email, 0))
        for _ in range(size):
            subject, body = rng.choice(PROBLEMS)
            number, created = len(tickets) + 1, rng.randrange(TODAY)
            closed = None if rng.random() < 0.15 else min(TODAY, created + rng.randrange(1, 30))
            tickets.append(
                (
                    number,
                    tenant,
                    rng.randrange(first, len(customers) + 1),
                    subject,
                    f"{body} Office: {rng.choice(PLACES)}.",
                    "open" if closed is None else "closed",
                    rng.choice(("low", "normal", "urgent")),
                    created,
                    closed,
                )
            )
            comments += [(number, "Asked for a screenshot."), (number, f"internal-{tenant} note")]
    db.execute("BEGIN")
    db.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?)", customers)
    db.executemany(
        "INSERT INTO tickets (id, tenant, customer_id, subject, body, status, priority,"
        " created_day, closed_day) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tickets,
    )
    db.executemany("INSERT INTO comments (ticket_id, body) VALUES (?, ?)", comments)
    db.execute("COMMIT")
    return db


def edit(db: sqlite3.Connection, ticket_id: int, body: str) -> None:
    """The trigger logs the change in the same transaction, so neither can exist alone."""
    db.execute("UPDATE tickets SET body = ?, version = version + 1 WHERE id = ?", (body, ticket_id))


def head(db: sqlite3.Connection) -> int:
    return db.execute("SELECT coalesce(max(seq), 0) FROM changes").fetchone()[0]
