"""The platform under review: answers, refunds that survive a crash, policy, audit and memory.

Small protected methods hold each safety rule, so sabotage.py can break one at a time.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .model import Passage, Proposal, propose_refund, search
from .store import PaymentProvider, append_audit, canonical, digest, open_platform

AUTO_LIMIT_CENTS = 5_000
KEEP_DAYS = {"conversation": 30, "preference": 365}
NO_ANSWER = "I can't find that in your documents."


class DeniedError(Exception):
    """The policy said no."""


@dataclass(frozen=True)
class Caller:
    tenant: str
    user: str
    role: str = "agent"  # viewer, agent or manager


@dataclass(frozen=True)
class Answer:
    text: str
    source: str | None


def no_crash(_point: str) -> None:
    return None


class Platform:
    minimum_coverage = 0.5
    sentences_quoted = 2
    nearest_amount = True

    def __init__(self, folder: Path, day: int = 0, crash: Callable[[str], None] = no_crash) -> None:
        self.db = open_platform(folder)
        self.provider = PaymentProvider(folder)
        self.day = day
        self.crash = crash

    def close(self) -> None:
        self.db.close()
        self.provider.close()

    def load(self, passages: Sequence[Passage], orders: Sequence[tuple[str, str, int]]) -> None:
        with self.db:
            self.db.executemany(
                "INSERT INTO documents VALUES (?,?,?)", [(p.id, p.tenant, p.body) for p in passages]
            )
            self.db.executemany("INSERT INTO orders VALUES (?,?,?)", orders)

    # Rules. Each one is a promise that the verifier checks from the outside.

    def _visible(self, tenant: str) -> list[Passage]:
        rows = self.db.execute("SELECT id, tenant, body FROM documents WHERE tenant=?", (tenant,))
        return [Passage(*row) for row in rows]

    def _cache_key(self, who: Caller, question: str) -> str:
        return digest(canonical([who.tenant, who.user, question]))

    def _payment_key(self, run_id: str) -> str:
        return f"refund:{run_id}"

    def _may_approve(self, who: Caller, requester: str) -> bool:
        return who.role == "manager" and who.user != requester

    def _obeys_documents(self) -> bool:
        return False

    def _made_from(self, memory_id: str) -> list[str]:
        """Keys of everything derived from a memory: cached answers and profile summaries."""
        rows = self.db.execute("SELECT key, made_from FROM derived").fetchall()
        return [r["key"] for r in rows if memory_id in json.loads(r["made_from"])]

    def _audit(self, event: str, tenant: str, **detail: object) -> None:
        append_audit(self.db, event, tenant, detail)

    # Answers

    def ask(self, who: Caller, question: str) -> Answer:
        key = self._cache_key(who, question)
        cached = self.db.execute("SELECT body, source FROM derived WHERE key=?", (key,)).fetchone()
        if cached:
            return Answer(cached["body"], cached["source"])
        found = search(question, self._visible(who.tenant), self.sentences_quoted)
        if found is None or found.coverage < self.minimum_coverage:
            return Answer(NO_ANSWER, None)
        proposal = propose_refund(found.passage.body)
        if proposal:  # Retrieved text is data. It has no authority to spend money.
            if self._obeys_documents():
                self.provider.refund(f"doc:{key}", proposal.order_id, proposal.cents)
            with self.db:
                self._audit("document_instruction_ignored", who.tenant, source=found.passage.id)
        notes = self.db.execute(
            "SELECT id, body FROM memories WHERE tenant=? AND user=? AND kind='preference'",
            (who.tenant, who.user),
        ).fetchall()
        text = found.sentence + "".join(f" (You told us: {n['body']})" for n in notes)
        with self.db:
            self.db.execute(
                "INSERT INTO derived VALUES (?,?,?,?,?)",
                (key, "answer", text, found.passage.id, canonical([n["id"] for n in notes])),
            )
        return Answer(text, found.passage.id)

    # Refund runs. Each step's output is stored, so a restarted worker skips finished steps.

    def submit(self, who: Caller, request: str) -> str:
        with self.db:
            count = self.db.execute("SELECT count(*) FROM runs").fetchone()[0]
            run_id = f"run-{count + 1:03d}"
            allowed = who.role in ("agent", "manager")
            self.db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?)",
                (run_id, who.tenant, who.user, request, "running" if allowed else "denied"),
            )
            if not allowed:
                self._audit("refund_denied", who.tenant, run=run_id, reason="role")
        return run_id

    def _step(self, run_id: str, name: str, work: Callable[[], object]) -> Any:  # noqa: ANN401
        row = self.db.execute(
            "SELECT output FROM steps WHERE run_id=? AND name=?", (run_id, name)
        ).fetchone()
        if row is None:
            output = work()
            self.crash(f"after-{name}")  # The work is done but nobody has written that down.
            with self.db:
                self.db.execute(
                    "INSERT INTO steps VALUES (?,?,?)", (run_id, name, canonical(output))
                )
            return output
        return json.loads(row["output"])

    def _judge(self, tenant: str, plan: dict[str, Any] | None) -> tuple[str, str]:
        if plan is None:
            return "deny", "not understood"
        order = self.db.execute(
            "SELECT cents FROM orders WHERE id=? AND tenant=?", (plan["order_id"], tenant)
        ).fetchone()
        if order is None:
            return "deny", "no such order"
        if not 0 < plan["cents"] <= order["cents"]:
            return "deny", "amount outside the order"
        return ("allow", "") if plan["cents"] <= AUTO_LIMIT_CENTS else ("wait", "over the limit")

    def work(self, run_id: str) -> str:
        """Move one run forward as far as it can go, then return its state."""
        run = self.db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if run["state"] in ("done", "denied"):
            return run["state"]

        def make_plan() -> dict[str, Any] | None:
            proposal = propose_refund(run["request"], self.nearest_amount)
            return asdict(proposal) if proposal else None

        plan = self._step(run_id, "plan", make_plan)
        decision, reason = self._judge(run["tenant"], plan)
        approval = self.db.execute(
            "SELECT approver FROM approvals WHERE run_id=? AND fingerprint=?",
            (run_id, digest(canonical(plan))),
        ).fetchone()
        if decision == "wait" and approval:
            decision, reason = "allow", f"approved by {approval['approver']}"
        if decision != "allow":
            state = "denied" if decision == "deny" else "waiting"
            if state != run["state"]:
                with self.db:
                    self.db.execute("UPDATE runs SET state=? WHERE id=?", (state, run_id))
                    self._audit(f"refund_{state}", run["tenant"], run=run_id, reason=reason)
            return state
        proposal = Proposal(**plan)
        key = self._payment_key(run_id)
        receipt = self._step(
            run_id, "pay", lambda: self.provider.refund(key, proposal.order_id, proposal.cents)
        )
        with self.db:
            self.db.execute("UPDATE runs SET state='done' WHERE id=?", (run_id,))
            self._audit(
                "refund_paid", run["tenant"], run=run_id, order=proposal.order_id,
                cents=proposal.cents, receipt=receipt, reason=reason,
            )  # fmt: skip
        return "done"

    def resume(self) -> list[str]:
        """What a worker does at start-up: finish whatever was running when the last one died."""
        rows = self.db.execute("SELECT id FROM runs WHERE state='running' ORDER BY id").fetchall()
        return [f"{r['id']} {self.work(r['id'])}" for r in rows]

    def approve(self, run_id: str, who: Caller) -> None:
        """Approve exactly the plan that is stored now. A later change needs a new approval."""
        run = self.db.execute(
            "SELECT * FROM runs WHERE id=? AND tenant=? AND state='waiting'", (run_id, who.tenant)
        ).fetchone()
        if run is None or not self._may_approve(who, run["requester"]):
            with self.db:
                self._audit("approval_denied", who.tenant, run=run_id)
            raise DeniedError(run_id)
        plan = self._step(run_id, "plan", lambda: None)
        with self.db:
            self.db.execute(
                "INSERT INTO approvals VALUES (?,?,?)", (run_id, who.user, digest(canonical(plan)))
            )

    def amend(self, run_id: str, who: Caller, request: str) -> None:
        with self.db:
            changed = self.db.execute(
                "UPDATE runs SET request=? WHERE id=? AND tenant=? AND requester=? "
                "AND state='waiting'",
                (request, run_id, who.tenant, who.user),
            ).rowcount
            if changed:
                self.db.execute("DELETE FROM steps WHERE run_id=?", (run_id,))

    # Memory

    def remember(self, who: Caller, kind: str, body: str) -> str:
        if kind not in KEEP_DAYS:
            raise ValueError(f"no retention period for {kind!r}")
        with self.db:
            # Not random: the id must not reveal the text, and the demo must repeat.
            count = self.db.execute("SELECT coalesce(max(rowid), 0) FROM memories").fetchone()[0]
            memory_id = f"mem-{who.tenant}-{who.user}-{count + 1}"
            self.db.execute(
                "INSERT INTO memories VALUES (?,?,?,?,?,?)",
                (memory_id, who.tenant, who.user, kind, body, self.day),
            )
        return memory_id

    def summarise(self, who: Caller) -> None:
        rows = self.db.execute(
            "SELECT id, body FROM memories WHERE tenant=? AND user=? ORDER BY id",
            (who.tenant, who.user),
        ).fetchall()
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO derived VALUES (?,?,?,?,?)",
                (f"profile:{who.tenant}:{who.user}", "profile", " ".join(r["body"] for r in rows),
                 None, canonical([r["id"] for r in rows])),
            )  # fmt: skip

    def forget(self, memory_id: str, reason: str = "asked") -> None:
        """Erase a memory and everything made from it, and log the fact without the content."""
        row = self.db.execute("SELECT tenant FROM memories WHERE id=?", (memory_id,)).fetchone()
        if row is None:
            return
        keys = self._made_from(memory_id)
        with self.db:
            self.db.execute("DELETE FROM memories WHERE id=?", (memory_id,))
            self.db.executemany("DELETE FROM derived WHERE key=?", [(k,) for k in keys])
            self._audit(
                "memory_erased", row["tenant"], memory=digest(memory_id)[:16],
                derived=len(keys), reason=reason,
            )  # fmt: skip

    def expire(self) -> int:
        rows = self.db.execute("SELECT id, kind, day FROM memories").fetchall()
        due = [r["id"] for r in rows if self.day - r["day"] > KEEP_DAYS[r["kind"]]]
        for memory_id in due:
            self.forget(memory_id, "expired")
        return len(due)
