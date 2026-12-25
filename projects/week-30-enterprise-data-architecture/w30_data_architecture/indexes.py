"""Ask SQLite how it will run a query, and work out how many rows that plan has to read."""

import re
import sqlite3
import time
from dataclasses import dataclass

LISTING = (
    "SELECT id, subject FROM tickets WHERE tenant = 'acme' AND status = 'open'"
    " ORDER BY created_day DESC LIMIT 20"
)
THREAD = "SELECT body FROM comments WHERE ticket_id = 1500"
CASES = [
    ("newest 20 open tickets", LISTING, "no index", None),
    ("newest 20 open tickets", LISTING, "(tenant)", "tickets (tenant)"),
    (
        "newest 20 open tickets",
        LISTING,
        "(tenant, status, created_day)",
        "tickets (tenant, status, created_day)",
    ),
    ("comments of one ticket", THREAD, "no index", None),
    ("comments of one ticket", THREAD, "(ticket_id)", "comments (ticket_id)"),
]


@dataclass(frozen=True)
class Plan:
    question: str
    index: str
    plan: str
    rows_read: int
    steps: int
    microseconds: float


def rows_to_read(db: sqlite3.Connection, sql: str, plan: list[str]) -> int:
    """Rows inside the range the plan walks. A plan in the right order stops at the LIMIT."""
    table = re.findall(r"FROM (\w+)", sql)[0]
    used = re.findall(r"(\w+)=\?", plan[0])  # the columns the index narrows by
    values = dict(re.findall(r"(\w+) = ('\w+'|\d+)", sql))
    where = " AND ".join(f"{c} = {values[c]}" for c in used) or "1"
    size = db.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]  # noqa: S608
    limit = re.search(r"LIMIT (\d+)", sql)
    sorts = any("TEMP B-TREE" in line for line in plan)
    return min(size, int(limit[1])) if limit and not sorts and set(used) == set(values) else size


def explain(db: sqlite3.Connection) -> list[Plan]:
    results = []
    for question, sql, label, definition in CASES:
        db.execute("DROP INDEX IF EXISTS trial")
        if definition:
            db.execute(f"CREATE INDEX trial ON {definition}")
        plan = [row["detail"] for row in db.execute(f"EXPLAIN QUERY PLAN {sql}")]
        steps = 0

        def tick() -> int:
            nonlocal steps
            steps += 1
            return 0

        db.set_progress_handler(tick, 1)  # called once per virtual machine instruction
        db.execute(sql).fetchall()
        db.set_progress_handler(None, 0)
        started = time.perf_counter()
        for _ in range(50):
            db.execute(sql).fetchall()
        spent = (time.perf_counter() - started) / 50 * 1e6
        text = "; ".join(plan)
        results.append(Plan(question, label, text, rows_to_read(db, sql, plan), steps, spent))
    db.execute("DROP INDEX IF EXISTS trial")
    return results
