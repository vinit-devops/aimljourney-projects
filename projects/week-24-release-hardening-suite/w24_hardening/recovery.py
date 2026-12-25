"""Crash a service that has been taking writes, restore it and measure what was lost.

Backups are real SQLite files. The clock is logical: one tick is one minute, and restore steps
have assumed durations.
"""

import hashlib
import math
import sqlite3
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .service import Release, open_database, start

TABLES = ("documents", "feedback")
DETECT_MINUTES = 3
OPEN_BACKUP_MINUTES = 2
VERIFY_MINUTES = 1
ROWS_PER_MINUTE = 500


def table_digests(database: sqlite3.Connection) -> dict[str, str]:
    queries = {
        "documents": "SELECT * FROM documents ORDER BY tenant, id",
        "feedback": "SELECT * FROM feedback ORDER BY id",
    }
    return {
        name: hashlib.sha256(repr(database.execute(sql).fetchall()).encode()).hexdigest()
        for name, sql in queries.items()
    }


@dataclass(frozen=True)
class Backup:
    path: Path
    minute: int
    digests: dict[str, str]  # taken from the live database, not from the copy


def take_backup(
    database: sqlite3.Connection, folder: Path, minute: int, tables: Sequence[str]
) -> Backup:
    path = folder / f"backup-{minute:04d}.sqlite"
    with sqlite3.connect(path) as copy:
        database.backup(copy)
        for table in set(TABLES) - set(tables):
            copy.execute(f"DROP TABLE {table}")  # table names come from TABLES above
    copy.close()
    return Backup(path, minute, table_digests(database))


@dataclass(frozen=True)
class Drill:
    lost_writes: int
    rpo_minutes: int
    rto_minutes: int
    problems: tuple[str, ...]


def restore(backup: Backup) -> tuple[sqlite3.Connection, tuple[str, ...]]:
    """Open a copy of the backup and prove it is whole before anybody uses it."""
    database = open_database()  # an empty schema first, so a missing table shows as missing rows
    source = sqlite3.connect(backup.path)
    try:
        state = source.execute("PRAGMA integrity_check").fetchone()[0]
        if state != "ok":
            return database, ("the backup file is damaged",)
        source.backup(database)
    except sqlite3.DatabaseError:
        return database, ("the backup file is damaged",)
    finally:
        source.close()
    database = _with_schema(database)
    found = table_digests(database)
    return database, tuple(
        f"{t} differs from the original" for t in TABLES if found[t] != backup.digests[t]
    )


def _with_schema(database: sqlite3.Connection) -> sqlite3.Connection:
    present = {row[0] for row in database.execute("SELECT name FROM sqlite_master")}
    if "feedback" not in present:
        database.execute(
            "CREATE TABLE feedback (id INTEGER, minute INTEGER, tenant TEXT, note TEXT)"
        )
    if "documents" not in present:
        database.execute("CREATE TABLE documents (tenant TEXT, id TEXT, text TEXT)")
    return database


def drill(release: Release, backup_every: int = 15, crash_at: int = 52) -> Drill:
    """One write a minute, a backup on schedule, then the live database is gone."""
    if backup_every < 1 or crash_at < 0:
        raise ValueError("backup interval must be positive and the crash cannot be in the past")
    with tempfile.TemporaryDirectory() as folder:
        service = start(release)
        backup = take_backup(service.database, Path(folder), 0, release.backup_tables)
        for minute in range(1, crash_at + 1):
            service.add_feedback(minute, "north", f"note {minute}")
            if minute % backup_every == 0:
                backup = take_backup(service.database, Path(folder), minute, release.backup_tables)
        service.database.close()
        restored, problems = restore(backup)
        last = restored.execute("SELECT coalesce(max(minute), 0) FROM feedback").fetchone()[0]
        rows = restored.execute("SELECT count(*) FROM feedback").fetchone()[0]
        total = rows + restored.execute("SELECT count(*) FROM documents").fetchone()[0]
        # A whole file can still serve nothing. Ask one real question before declaring victory.
        reply = start(release, restored).ask("demo-north", "What is the rule for the badge?")
        if reply.status != "answered":
            problems = (*problems, "the restored service cannot answer")
        restored.close()
    copying = math.ceil(total / ROWS_PER_MINUTE)
    rto = DETECT_MINUTES + OPEN_BACKUP_MINUTES + copying + VERIFY_MINUTES
    return Drill(crash_at - rows, crash_at - last, rto, problems)
