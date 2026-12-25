"""Replace tickets.priority (text) with tickets.severity (number) while the old app keeps running.

Phases: start, expanded, backfilled, contracted. Everything before the last one can be undone.
"""

import sqlite3

TO_NUMBER = "CASE {} WHEN 'low' THEN 1 WHEN 'normal' THEN 2 WHEN 'urgent' THEN 3 END"
TO_TEXT = "CASE {} WHEN 1 THEN 'low' WHEN 2 THEN 'normal' WHEN 3 THEN 'urgent' END"
# Old and new app versions run side by side during a release. These keep both columns true
# whichever version writes. `IS NOT` stops the two triggers from calling each other forever.
SYNC = f"""
CREATE TRIGGER old_app_updates AFTER UPDATE OF priority ON tickets
  WHEN {TO_NUMBER.format("new.priority")} IS NOT new.severity
  BEGIN UPDATE tickets SET severity = {TO_NUMBER.format("new.priority")} WHERE id = new.id; END;
CREATE TRIGGER new_app_updates AFTER UPDATE OF severity ON tickets
  WHEN {TO_TEXT.format("new.severity")} IS NOT new.priority
  BEGIN UPDATE tickets SET priority = {TO_TEXT.format("new.severity")} WHERE id = new.id; END;
CREATE TRIGGER old_app_inserts AFTER INSERT ON tickets WHEN new.severity IS NULL
  BEGIN UPDATE tickets SET severity = {TO_NUMBER.format("new.priority")} WHERE id = new.id; END;
"""  # noqa: S608 - fixed text only
TRIGGERS = ("old_app_updates", "new_app_updates", "old_app_inserts")


class MigrationError(Exception):
    pass


class Migration:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS migration (phase TEXT NOT NULL)")
        db.execute(
            "INSERT INTO migration SELECT 'start' WHERE NOT EXISTS (SELECT 1 FROM migration)"
        )

    @property
    def phase(self) -> str:
        return self.db.execute("SELECT phase FROM migration").fetchone()[0]

    def _move(self, allowed: tuple[str, ...], to: str, *statements: str) -> None:
        if self.phase not in allowed:
            raise MigrationError(f"cannot go from {self.phase} to {to}")
        # SQLite can roll back schema changes, so a failed step leaves the old phase intact.
        script = ";\n".join(s.rstrip().rstrip(";") for s in statements)
        try:
            self.db.executescript(
                f"BEGIN IMMEDIATE; {script}; UPDATE migration SET phase = '{to}'; COMMIT;"  # noqa: S608
            )
        except sqlite3.Error:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def expand(self) -> None:
        """Adding a nullable column doesn't rewrite the table, so it is quick at any size."""
        self._move(("start",), "expanded", "ALTER TABLE tickets ADD COLUMN severity INTEGER", SYNC)

    def backfill_batch(self, size: int = 500) -> int:
        """Short transactions let other writers in. Progress lives in the data itself."""
        if self.phase != "expanded":
            raise MigrationError(f"cannot backfill in phase {self.phase}")
        unknown = self.db.execute(
            "SELECT count(*) FROM tickets"  # noqa: S608
            f" WHERE severity IS NULL AND {TO_NUMBER.format('priority')} IS NULL"
        ).fetchone()[0]
        if unknown:  # these would stay NULL, and the backfill would never finish
            raise MigrationError(f"{unknown} rows hold a priority we have no number for")
        done = self.db.execute(
            f"UPDATE tickets SET severity = {TO_NUMBER.format('priority')} WHERE id IN"  # noqa: S608
            " (SELECT id FROM tickets WHERE severity IS NULL ORDER BY id LIMIT ?)",
            (size,),
        ).rowcount
        if done == 0:
            self._move(("expanded",), "backfilled")
        return done

    def mismatches(self) -> int:
        sql = f"SELECT count(*) FROM tickets WHERE severity IS NOT {TO_NUMBER.format('priority')}"  # noqa: S608
        return self.db.execute(sql).fetchone()[0]

    def contract(self) -> None:
        """Point of no return: only after no running app version reads the old column."""
        if self.phase == "backfilled" and (wrong := self.mismatches()):
            raise MigrationError(f"{wrong} rows disagree, refusing to drop the old column")
        drops = [f"DROP TRIGGER {name}" for name in TRIGGERS]
        self._move(
            ("backfilled",), "contracted", *drops, "ALTER TABLE tickets DROP COLUMN priority"
        )

    def rollback(self) -> None:
        """Safe before contract: the triggers kept `priority` current for the old app."""
        drops = [f"DROP TRIGGER {name}" for name in TRIGGERS]
        self._move(
            ("expanded", "backfilled"), "start", *drops, "ALTER TABLE tickets DROP COLUMN severity"
        )
