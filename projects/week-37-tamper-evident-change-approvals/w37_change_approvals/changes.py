"""Change requests for settings: explicit states, and rules that are checked again at the end."""

import sqlite3
from dataclasses import dataclass

from .audit import digest, record
from .db import transaction

MOVES = {
    "draft": {"in review", "withdrawn"},
    "in review": {"in review", "applied", "rejected", "withdrawn"},
    "applied": set[str](),
    "rejected": set[str](),
    "withdrawn": set[str](),
}
RISKY_CENTS = 250_000


class Blocked(Exception):
    """The change may not go on. The message lists every reason."""


@dataclass(frozen=True)
class Change:
    id: str
    author: str
    setting: str
    value: int
    reason: str
    base_version: int
    state: str

    @property
    def digest(self) -> str:
        """What reviewers approve. Any edit gives a new digest and leaves old approvals behind."""
        return digest([self.setting, self.value, self.reason, self.base_version])


class Changes:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def get(self, change_id: str) -> Change:
        row = self.db.execute("SELECT * FROM changes WHERE id = ?", (change_id,)).fetchone()
        if row is None:
            raise KeyError(change_id)
        return Change(*row)

    def _setting(self, name: str) -> tuple[int, int]:
        row = self.db.execute(
            "SELECT value, version FROM settings WHERE name = ?", (name,)
        ).fetchone()
        if row is None:
            raise KeyError(name)
        return row

    def _role(self, person: str) -> str:
        row = self.db.execute("SELECT role FROM people WHERE name = ?", (person,)).fetchone()
        return row[0] if row else "unknown"

    def _refuse(self, actor: str, action: str, change: Change, reasons: list[str]) -> None:
        """Log a refusal in its own transaction. Attempts are worth knowing about."""
        with transaction(self.db):
            record(self.db, actor, f"{action}.blocked", change.id, reasons="; ".join(reasons))
        raise Blocked("; ".join(reasons))

    def _move(self, change: Change, state: str) -> None:
        if state not in MOVES[change.state]:
            raise Blocked(f"a change that is {change.state} can't become {state}")
        self.db.execute("UPDATE changes SET state = ? WHERE id = ?", (state, change.id))

    def propose(self, change_id: str, author: str, setting: str, value: int, reason: str) -> None:
        _, version = self._setting(setting)
        with transaction(self.db):
            self.db.execute(
                "INSERT INTO changes VALUES (?, ?, ?, ?, ?, ?, 'draft')",
                (change_id, author, setting, value, reason, version),
            )
            record(self.db, author, "change.proposed", change_id, setting=setting, value=value)

    def edit(self, change_id: str, actor: str, value: int) -> None:
        with transaction(self.db):
            # The conditions are part of the write, so a change can't be applied in between.
            edited = self.db.execute(
                "UPDATE changes SET value = ? WHERE id = ? AND author = ?"
                " AND state IN ('draft', 'in review')",
                (value, change_id, actor),
            ).rowcount
            if edited:
                record(self.db, actor, "change.edited", change_id, value=value)
        if not edited:
            reason = "only the author can edit an open change"
            self._refuse(actor, "change.edit", self.get(change_id), [reason])

    def submit(self, change_id: str, actor: str) -> None:
        with transaction(self.db):
            self._move(self.get(change_id), "in review")
            record(self.db, actor, "change.submitted", change_id)

    def close(self, change_id: str, actor: str, state: str) -> None:
        with transaction(self.db):
            self._move(self.get(change_id), state)
            record(self.db, actor, f"change.{state}", change_id)

    def run_check(self, change_id: str) -> bool:
        """An automatic check of exactly this content: the limit must stay within sane bounds."""
        change = self.get(change_id)
        passed = 0 < change.value <= 1_000_000
        with transaction(self.db):
            self.db.execute(
                "INSERT OR REPLACE INTO checks VALUES (?, ?, ?)", (change_id, change.digest, passed)
            )
            record(self.db, "ci", "change.checked", change_id, passed=int(passed))
        return passed

    def approve(self, change_id: str, person: str) -> None:
        change = self.get(change_id)
        reasons = []
        if change.state != "in review":
            reasons.append(f"the change is {change.state}")
        if person == change.author:
            reasons.append("authors can't approve their own change")
        if self._role(person) not in ("engineer", "finance"):
            reasons.append(f"{person} has no right to approve")
        if reasons:
            self._refuse(person, "change.approve", change, reasons)
        with transaction(self.db):
            self.db.execute(
                "INSERT OR REPLACE INTO approvals VALUES (?, ?, ?)",
                (change_id, person, change.digest),
            )
            record(self.db, person, "change.approved", change_id, digest=change.digest[:12])

    def violations(self, change: Change) -> list[str]:
        """Every rule that would be broken by applying the change right now."""
        rows = self.db.execute(
            "SELECT person, digest FROM approvals WHERE change = ?", (change.id,)
        ).fetchall()
        valid = {p for p, seen in rows if seen == change.digest and p != change.author}
        problems = []
        if change.state != "in review":
            problems.append(f"the change is {change.state}")
        risky = change.value > RISKY_CENTS
        needed = 2 if risky else 1
        if len(valid) < needed:
            stale = sum(seen != change.digest for _, seen in rows)
            note = f" ({stale} for an older text)" if stale else ""
            problems.append(f"{len(valid)} of {needed} approvals{note}")
        if risky and not any(self._role(person) == "finance" for person in valid):
            problems.append("a risky change needs someone from finance")
        check = self.db.execute(
            "SELECT passed FROM checks WHERE change = ? AND digest = ?", (change.id, change.digest)
        ).fetchone()
        if check is None or not check[0]:
            problems.append("no passing check for this text")
        if self._setting(change.setting)[1] != change.base_version:
            problems.append("the setting changed since this was written")
        return problems

    def apply(self, change_id: str, actor: str) -> bool:
        """Put the change into effect. Returns False if that already happened."""
        problems: list[str] = []
        with transaction(self.db):
            change = self.get(change_id)
            if change.state == "applied":
                return False
            # Check and write in one transaction, so no edit can slip in between.
            problems = self.violations(change)
            if not problems:
                self._move(change, "applied")
                self.db.execute(
                    "UPDATE settings SET value = ?, version = version + 1 WHERE name = ?",
                    (change.value, change.setting),
                )
                record(self.db, actor, "change.applied", change_id, value=change.value)
        if problems:
            self._refuse(actor, "change.apply", change, problems)
        return True
