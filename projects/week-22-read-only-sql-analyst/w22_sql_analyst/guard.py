"""Run untrusted SQL inside limits that the database enforces.

Nothing here looks at the SQL text. SQLite itself reports every action while it compiles a
statement, and refuses the ones that are not on the list.
"""

import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .data import TENANTS

# Each view shows one tenant's rows and leaves the tenant column out.
VIEWS = {
    "customers": ("id", "name", "city", "segment", "signed_up", "email"),
    "orders": ("id", "customer_id", "ordered_on", "status", "total_cents"),
    "order_items": ("id", "order_id", "product_id", "quantity", "unit_cents"),
    "products": ("id", "name", "category"),
}
SHARED = {"products"}
SENSITIVE = {("customers", "email")}
FUNCTIONS = frozenset(
    "abs avg coalesce count date group_concat hex ifnull julianday length like lower max min"
    " nullif rank round row_number strftime substr substring sum total trim upper zeroblob".split()
)
MAX_ROWS = 200
MAX_STEPS = 3_000_000  # SQLite virtual machine instructions, the same on every computer
MAX_SECONDS = 5.0
MAX_VALUE_BYTES = 1_000_000
CHECK_EVERY = 1000


class Refused(Exception):
    """The database would not run this statement. `layer` names the control that stopped it."""

    def __init__(self, layer: str, message: str) -> None:
        super().__init__(message)
        self.layer = layer
        self.message = message


class NeedsApproval(Refused):
    def __init__(self, columns: tuple[str, ...]) -> None:
        super().__init__("approval", f"a person must approve reading {', '.join(columns)}")
        self.columns = columns


@dataclass(frozen=True)
class Rows:
    columns: tuple[str, ...]
    rows: list[tuple[object, ...]]
    truncated: bool


class _Authorizer:
    """SQLite calls this for every table, column, function and action a statement uses."""

    def __init__(
        self, approved: frozenset[str], inner: dict[str, str], stored: frozenset[str]
    ) -> None:
        self._approved = approved
        self._inner = inner
        self._stored = stored
        self.refused: list[str] = []
        self.sensitive: set[str] = set()

    def __call__(
        self, action: int, first: str | None, second: str | None, _db: str | None, via: str | None
    ) -> int:
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in FUNCTIONS:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if first in VIEWS:
                if (first, second) not in SENSITIVE or f"{first}.{second}" in self._approved:
                    return sqlite3.SQLITE_OK
                self.sensitive.add(f"{first}.{second}")
                return sqlite3.SQLITE_DENY
            # `via` names the view that contains the read, but also a CTE, and a query may call
            # its CTE "customers". So only the inner view, whose name cannot be guessed, may
            # read a base table. The outer view holds nothing but already filtered rows.
            if first == self._inner.get(via or "") or (via in VIEWS and first in self._inner):
                return sqlite3.SQLITE_OK
            # count(*) over a CTE or subquery reports a read of no column in an unknown table.
            if second == "" and first and not self._is_stored(first):
                return sqlite3.SQLITE_OK
        self.refused.append(f"action {action} on {first or second or 'the database'}")
        return sqlite3.SQLITE_DENY

    def _is_stored(self, name: str) -> bool:
        return name.lower() in self._stored or name.lower().startswith(("sqlite_", "pragma_"))


@contextmanager
def _connect(
    path: Path, tenant: str, approved: frozenset[str]
) -> Iterator[tuple[sqlite3.Connection, dict[str, str]]]:
    if tenant not in TENANTS:
        raise ValueError(f"unknown tenant {tenant!r}")
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 20_000)
        inner: dict[str, str] = {}
        for name, columns in VIEWS.items():
            # A view cannot take parameters. The tenant was checked against a fixed list above.
            rule = "" if name in SHARED else f" WHERE tenant = '{tenant}'"
            secret = f"v_{secrets.token_hex(16)}"
            # The authorizer is not told about a column used in JOIN ... USING, which would be
            # enough to test guesses. Without approval the value is not in the view at all.
            picked = ", ".join(
                f"NULL AS {c}" if (name, c) in SENSITIVE and f"{name}.{c}" not in approved else c
                for c in columns
            )
            query = f"SELECT {picked} FROM raw_{name}{rule}"  # noqa: S608 - fixed names only
            db.execute(f"CREATE TEMP VIEW {secret} AS {query}")
            db.execute(f"CREATE TEMP VIEW {name} AS SELECT * FROM {secret}")  # noqa: S608
            inner[secret] = f"raw_{name}"
        db.execute("PRAGMA query_only = ON")
        yield db, inner


def run_guarded(path: Path, tenant: str, sql: str, approved: frozenset[str] = frozenset()) -> Rows:
    """Run one statement for one tenant, on a fresh connection that is closed afterwards."""
    deadline = time.monotonic() + MAX_SECONDS
    steps = 0

    def out_of_budget() -> bool:
        nonlocal steps
        steps += CHECK_EVERY
        return steps > MAX_STEPS or time.monotonic() > deadline

    with _connect(path, tenant, approved) as (db, inner):
        names = db.execute("SELECT name FROM main.sqlite_schema").fetchall()
        stored = frozenset(name.lower() for (name,) in names) | frozenset(inner)
        authorizer = _Authorizer(approved, inner, stored)
        db.set_authorizer(authorizer)
        db.set_progress_handler(out_of_budget, CHECK_EVERY)
        try:
            cursor = db.execute(sql)
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except (sqlite3.Error, sqlite3.Warning) as exc:
            raise _explain(exc, authorizer) from exc
        columns = tuple(c[0] for c in cursor.description or ())
        return Rows(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)


def _explain(exc: Exception, authorizer: _Authorizer) -> Refused:
    # Anything outright forbidden wins, so an approval can never be requested for it.
    if authorizer.refused:
        return Refused("authorizer", "this statement does something that is not allowed")
    if authorizer.sensitive:
        return NeedsApproval(tuple(sorted(authorizer.sensitive)))
    text = str(exc)
    if "interrupted" in text:
        return Refused("work limit", "the query needed too much work")
    if "too big" in text or "too large" in text:
        return Refused("size limit", "a value or the statement was too large")
    if "one statement" in text:
        return Refused("single statement", "only one statement per call")
    return Refused("sql error", text)
