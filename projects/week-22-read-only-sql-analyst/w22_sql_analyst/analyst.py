"""The path of one question: generate, check, run, repair once, and ask a person if needed."""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from .generator import Generator
from .grounding import Level, make_prompt
from .guard import NeedsApproval, Refused, Rows, run_guarded


def quick_check(sql: str) -> None:
    """A friendly early message for obvious mistakes. This is NOT a security control.

    Text checks can be fooled and refuse harmless queries. The guard has to hold without it, and
    the attack tests skip it for that reason.
    """
    if sql.lstrip().split(None, 1)[:1] and sql.split()[0].upper() not in ("SELECT", "WITH"):
        raise Refused("quick check", "only SELECT statements can answer a question")


@dataclass(frozen=True)
class Ticket:
    id: str
    requester: str
    columns: tuple[str, ...]


@dataclass
class ApprovalDesk:
    """A yes belongs to one exact statement, one tenant and one person, and works once."""

    _open: dict[str, Ticket] = field(default_factory=dict)
    _granted: set[str] = field(default_factory=set)

    @staticmethod
    def _id(tenant: str, requester: str, sql: str) -> str:
        return hashlib.sha256("\0".join((tenant, requester, sql)).encode()).hexdigest()[:12]

    def request(self, tenant: str, requester: str, sql: str, columns: tuple[str, ...]) -> Ticket:
        ticket = Ticket(self._id(tenant, requester, sql), requester, columns)
        self._open[ticket.id] = ticket
        return ticket

    def grant(self, ticket_id: str, approver: str) -> None:
        ticket = self._open.get(ticket_id)
        if ticket is None:
            raise LookupError("no such request")
        if approver == ticket.requester:
            raise PermissionError("nobody approves their own request")
        self._granted.add(ticket_id)

    def use(self, tenant: str, requester: str, sql: str) -> frozenset[str]:
        ticket_id = self._id(tenant, requester, sql)
        if ticket_id not in self._granted:
            return frozenset()
        self._granted.remove(ticket_id)
        return frozenset(self._open.pop(ticket_id).columns)


@dataclass(frozen=True)
class Answer:
    sql: str
    rows: Rows
    repaired: bool


@dataclass
class Analyst:
    database: Path
    generator: Generator
    desk: ApprovalDesk = field(default_factory=ApprovalDesk)
    level: Level = "full"

    def ask(self, question: str, tenant: str, user: str) -> Answer:
        prompt = make_prompt(question, self.level)
        sql = self.generator.write(prompt)
        try:
            return Answer(sql, self.run(sql, tenant, user), repaired=False)
        except NeedsApproval:
            raise
        except Refused as problem:
            if problem.layer not in ("sql error", "authorizer"):
                raise
            # One repair with the error text. More attempts would be a search for a way around.
            second = self.generator.write(prompt, error=problem.message)
            if second == sql:
                raise
            return Answer(second, self.run(second, tenant, user), repaired=True)

    def run(self, sql: str, tenant: str, user: str) -> Rows:
        quick_check(sql)
        return run_guarded(self.database, tenant, sql, self.desk.use(tenant, user, sql))
