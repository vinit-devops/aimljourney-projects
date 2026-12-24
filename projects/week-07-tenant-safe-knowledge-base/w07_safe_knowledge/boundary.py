"""A database connection that can only see rows its caller may read.

This is the piece that doesn't rely on anyone remembering a filter. SQLite has no row-level
security, so two real SQLite features stand in for it: views that apply the policy, and an
authorizer callback that refuses every other route to the tables underneath.
"""

import secrets
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from .contracts import AccessDenied, Authority

MAX_ROWS = 1000
MAX_STEPS = 2_000_000  # SQLite virtual machine steps, so one query can't run for ever

POLICY = """
  c.tenant = caller_tenant() AND caller_has_label(c.label)
  AND EXISTS (SELECT 1 FROM main.acl a WHERE a.tenant = c.tenant AND a.doc_id = c.doc_id
              AND a.effect = 'allow' AND caller_is(a.principal))
  AND NOT EXISTS (SELECT 1 FROM main.acl a WHERE a.tenant = c.tenant AND a.doc_id = c.doc_id
                  AND a.effect = 'deny' AND caller_is(a.principal))
"""


class ScopedConnection:
    """Read-only SQL over `my_chunks` and `my_terms`. Nothing else is reachable."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def rows(self, sql: str, args: Sequence[object] = ()) -> list[sqlite3.Row]:
        # EXPLAIN would print the hidden view names, and SQLite has no authorizer code for it.
        if sql.split(None, 1)[0].upper() not in {"SELECT", "WITH"}:
            raise AccessDenied("only SELECT is allowed")
        steps = 0

        def tick() -> int:
            nonlocal steps
            steps += 10_000
            return steps > MAX_STEPS

        self._db.set_progress_handler(tick, 10_000)
        try:
            return self._db.execute(sql, args).fetchmany(MAX_ROWS)
        except sqlite3.DatabaseError as exc:
            # SQLite's own message can name hidden tables, so the caller gets a plain one.
            raise AccessDenied("query refused") from exc


@contextmanager
def scoped(path: Path, authority: Authority) -> Iterator[ScopedConnection]:
    """Open a connection locked to one authority. The lock goes on before any caller SQL runs."""
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.create_function("caller_tenant", 0, lambda: authority.caller.tenant)
    db.create_function("caller_has_label", 1, lambda label: label in authority.labels)
    db.create_function("caller_is", 1, lambda principal: principal in authority.principals)
    # The authorizer is told which view a read came through. A query can name its own CTE
    # "my_chunks" and SQLite reports that name, so trust only a name nobody can guess.
    guard = f"policy_{secrets.token_hex(16)}"
    db.execute(f"CREATE TEMP VIEW {guard} AS SELECT c.* FROM main.chunks c WHERE {POLICY}")  # noqa: S608
    db.execute(f"CREATE TEMP VIEW my_chunks AS SELECT * FROM {guard}")  # noqa: S608
    db.execute(
        f"""CREATE TEMP VIEW {guard}_terms AS SELECT t.chunk_id, t.term, t.tf
            FROM main.terms t WHERE t.chunk_id IN
              (SELECT c.chunk_id FROM main.chunks c WHERE {POLICY})"""  # noqa: S608
    )
    db.execute(f"CREATE TEMP VIEW my_terms AS SELECT * FROM {guard}_terms")  # noqa: S608
    trusted = {guard, f"{guard}_terms"}
    readable = {"my_chunks", "my_terms", "json_each", *trusted}

    def authorizer(
        action: int, table: str | None, _column: str | None, _db: str | None, view: str | None
    ) -> int:
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and (table in readable or view in trusted):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    db.set_authorizer(authorizer)
    try:
        yield ScopedConnection(db)
    finally:
        db.close()
