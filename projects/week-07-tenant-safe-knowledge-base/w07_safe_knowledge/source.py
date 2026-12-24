"""The source of truth: documents, their access lists, group membership, outbox and audit log.

Every change to a document bumps its version and writes an outbox row in the same transaction.
Either both are saved or neither is, so the index can never miss a committed change.
"""

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .contracts import AccessDenied, Authority, Caller, Document, World

SCHEMA = """
CREATE TABLE agents (id TEXT PRIMARY KEY, actions TEXT NOT NULL, labels TEXT NOT NULL);
CREATE TABLE tenants (id TEXT PRIMARY KEY, enabled_agents TEXT NOT NULL, labels TEXT NOT NULL);
CREATE TABLE users (tenant TEXT, id TEXT, actions TEXT NOT NULL, PRIMARY KEY (tenant, id));
CREATE TABLE members (tenant TEXT, grp TEXT, member TEXT, PRIMARY KEY (tenant, grp, member));
CREATE TABLE documents (
  tenant TEXT, id TEXT, version INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL, label TEXT NOT NULL, allow TEXT NOT NULL, deny TEXT NOT NULL,
  text TEXT NOT NULL, PRIMARY KEY (tenant, id));
CREATE TABLE outbox (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant TEXT, doc_id TEXT, version INTEGER,
  done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant TEXT, user TEXT, agent TEXT, action TEXT,
  outcome TEXT, detail TEXT);
"""


@dataclass(frozen=True)
class Snapshot:
    """The current state of one document. A deleted one keeps its version but no text."""

    tenant: str
    version: int
    deleted: bool
    document: Document


class Source:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete = ON")  # overwrite deleted text, don't just unlink it
        self.db.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def seed(self, world: World) -> None:
        with self.transaction():
            for name, agent in world.agents.items():
                row = (name, json.dumps(agent.actions), json.dumps(agent.labels))
                self.db.execute("INSERT INTO agents VALUES (?, ?, ?)", row)
            for name, tenant in world.tenants.items():
                row = (name, json.dumps(tenant.enabled_agents), json.dumps(tenant.agent_labels))
                self.db.execute("INSERT INTO tenants VALUES (?, ?, ?)", row)
                for user, actions in tenant.users.items():
                    row = (name, user, json.dumps(actions))
                    self.db.execute("INSERT INTO users VALUES (?, ?, ?)", row)
                for group, members in tenant.groups.items():
                    rows = [(name, group, member) for member in members]
                    self.db.executemany("INSERT INTO members VALUES (?, ?, ?)", rows)
        for name, tenant in world.tenants.items():
            for document in tenant.documents:
                self.save(name, document)

    # Changes made by the tenant's own document system -------------------------------------

    def save(self, tenant: str, document: Document) -> int:
        """Create or replace a document. Narrowing its access list is just another version."""
        with self.transaction():
            return self._write(tenant, document, deleted=False)

    def delete(self, tenant: str, doc_id: str) -> int:
        """Keep a tombstone (id and version only) so a late retry can't bring the text back."""
        empty = Document(id=doc_id, title="", label="restricted", allow=[], text="")
        with self.transaction():
            if self.current(tenant, [doc_id]).get(doc_id) is None:
                raise KeyError(doc_id)
            return self._write(tenant, empty, deleted=True)

    def _write(self, tenant: str, d: Document, deleted: bool) -> int:
        access = (json.dumps(d.allow), json.dumps(d.deny))
        row = self.db.execute(
            """INSERT INTO documents VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (tenant, id) DO UPDATE SET version = version + 1,
                 deleted = excluded.deleted, title = excluded.title, label = excluded.label,
                 allow = excluded.allow, deny = excluded.deny, text = excluded.text
               RETURNING version""",
            (tenant, d.id, deleted, d.title, d.label, *access, d.text),
        ).fetchone()
        self.db.execute(
            "INSERT INTO outbox (tenant, doc_id, version) VALUES (?, ?, ?)",
            (tenant, d.id, row["version"]),
        )
        return int(row["version"])

    def remove_member(self, tenant: str, group: str, member: str) -> None:
        with self.transaction():
            self.db.execute(
                "DELETE FROM members WHERE tenant = ? AND grp = ? AND member = ?",
                (tenant, group, member),
            )

    # Reads used by the retrieval side -----------------------------------------------------

    def snapshot(self, tenant: str, doc_id: str) -> Snapshot:
        r = self.db.execute(
            "SELECT * FROM documents WHERE tenant = ? AND id = ?", (tenant, doc_id)
        ).fetchone()
        document = Document(
            id=r["id"],
            title=r["title"],
            label=r["label"],
            allow=json.loads(r["allow"]),
            deny=json.loads(r["deny"]),
            text=r["text"],
        )
        return Snapshot(tenant, r["version"], bool(r["deleted"]), document)

    def current(self, tenant: str, doc_ids: Iterable[str]) -> dict[str, int]:
        """Versions of the documents that still exist. Deleted ones are simply absent."""
        rows = self.db.execute(
            """SELECT id, version FROM documents WHERE tenant = ? AND NOT deleted
               AND id IN (SELECT value FROM json_each(?))""",
            (tenant, json.dumps(sorted(set(doc_ids)))),
        )
        return {r["id"]: r["version"] for r in rows}

    def authorize(self, caller: Caller, action: str) -> Authority:
        """Intersect tenant, user and agent rights. Read live, so revocation is immediate."""
        row = self.db.execute(
            """SELECT u.actions AS user_actions, a.actions AS agent_actions,
                      a.labels AS agent_labels, t.labels AS tenant_labels, t.enabled_agents
               FROM users u JOIN tenants t ON t.id = u.tenant JOIN agents a ON a.id = ?
               WHERE u.tenant = ? AND u.id = ?""",
            (caller.agent, caller.tenant, caller.user),
        ).fetchone()
        if row is None or caller.agent not in json.loads(row["enabled_agents"]):
            self.record(caller, action, "denied", "unknown or disabled identity")
            raise AccessDenied("not allowed")
        actions = frozenset(json.loads(row["user_actions"])) & set(json.loads(row["agent_actions"]))
        if action not in actions:
            self.record(caller, action, "denied", "action outside the intersection")
            raise AccessDenied("not allowed")
        groups = self.db.execute(
            """WITH RECURSIVE reach(p) AS (
                 VALUES (?)
                 UNION  -- UNION drops repeats, so a cycle of nested groups still ends
                 SELECT 'group:' || m.grp FROM members m JOIN reach ON m.member = reach.p
                 WHERE m.tenant = ?)
               SELECT p FROM reach""",
            (f"user:{caller.user}", caller.tenant),
        )
        labels = frozenset(json.loads(row["agent_labels"])) & set(json.loads(row["tenant_labels"]))
        return Authority(caller, actions, labels, frozenset(r["p"] for r in groups))

    def record(self, caller: Caller, action: str, outcome: str, detail: str) -> None:
        """Audit rows name both the user (subject) and the agent (actor), and hold no text."""
        self.db.execute(
            "INSERT INTO audit (tenant, user, agent, action, outcome, detail)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (caller.tenant, caller.user, caller.agent, action, outcome, detail),
        )
