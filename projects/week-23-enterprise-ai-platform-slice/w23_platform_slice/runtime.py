"""The two workflows. This module knows the steps and the ports, and no concrete module."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, replace

from .contracts import ActionRun, Actor, Answer, AuditEvent, Citation, DecisionRequest, Refund
from .ports import (
    Gateway,
    PlatformError,
    Policy,
    Retrieval,
    Store,
    StoredRun,
    User,
    sentences,
)

AGENT = Actor(kind="agent", id="support-agent")
REFUND_TOOL = Actor(kind="tool", id="refunds.create")


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Platform:
    retrieval: Retrieval
    gateway: Gateway
    policy: Policy
    store: Store
    new_id: Callable[[], str]

    def _require(self, user: User, permission: str) -> None:
        ruling = self.policy.can(user, permission)
        if ruling.effect != "allow":
            raise PlatformError("forbidden", ruling.reason)

    async def answer(self, user: User, question: str, request_id: str) -> Answer:
        self._require(user, "answers.ask")
        run_id = self.new_id()
        passages = self.retrieval.search(user.tenant, question, limit=3)
        draft = await self.gateway.draft(user.tenant, question, passages)
        source = next((p for p in passages if p.document_id == draft.source), None)
        # A citation counts only if we retrieved the document and the sentence is really in it.
        if source and draft.text in sentences(source.text):
            cited = Citation(
                document_id=source.document_id, version=source.version, quote=draft.text
            )
            result = Answer(run_id=run_id, status="answered", text=draft.text, citations=[cited])
        else:
            text = "I can't find that in your documents."
            result = Answer(run_id=run_id, status="refused", text=text, citations=[])
        resource = source.document_id if source else "none"
        person = Actor(kind="user", id=user.id)
        with self.store.transaction():
            self.store.record(
                user.tenant, run_id, request_id, [person, AGENT], "answer", resource, result.status
            )
        return result

    async def request_action(
        self, user: User, instruction: str, key: str, request_id: str
    ) -> ActionRun:
        self._require(user, "actions.request")
        asked = fingerprint(f"{user.id}\n{instruction}")
        if earlier := self._replay(user.tenant, key, asked):
            return earlier
        proposal = await self.gateway.propose(user.tenant, instruction)
        # Another request with this key may have finished while we waited for the model.
        if earlier := self._replay(user.tenant, key, asked):
            return earlier
        run_id = self.new_id()
        person = Actor(kind="user", id=user.id)
        effect = "deny"
        if proposal is None:
            reason = "the agent could not find an order number and an amount"
            run = ActionRun(run_id=run_id, status="denied", reason=reason)
        else:
            ruling = self.policy.refund(user, self.store.order(proposal.order_id), proposal)
            effect = ruling.effect
            status = "denied" if effect == "deny" else "waiting_for_approval"
            run = ActionRun(
                run_id=run_id,
                status=status,
                reason=ruling.reason,
                proposal=proposal,
                proposal_hash=fingerprint(proposal.model_dump_json()),
            )
        stored = StoredRun(user.tenant, user.id, request_id, run)
        with self.store.transaction():
            self.store.remember_key(user.tenant, key, asked, run_id)
            self.store.record(
                user.tenant,
                run_id,
                request_id,
                [person, AGENT],
                "action.propose",
                f"order/{proposal.order_id}" if proposal else "none",
                run.status,
            )
            if proposal and effect == "allow":
                stored = self._execute(stored, proposal, [person, AGENT], request_id)
            self.store.save_run(stored)
        return stored.run

    def _replay(self, tenant: str, key: str, asked: str) -> ActionRun | None:
        """The same key and request give the same run. The same key alone is a caller's bug."""
        found = self.store.find_key(tenant, key)
        if found is None:
            return None
        if found[0] != asked:
            raise PlatformError("key_reused", "this idempotency key belongs to another request")
        return self._load(tenant, found[1]).run

    def _load(self, tenant: str, run_id: str) -> StoredRun:
        stored = self.store.run(tenant, run_id)
        if stored is None:
            raise PlatformError("not_found", "no such run")
        return stored

    def _execute(
        self, stored: StoredRun, refund: Refund, actors: list[Actor], request_id: str
    ) -> StoredRun:
        """Pay, and record who caused it. The caller holds the transaction open."""
        receipt = self.store.pay_refund(stored.run.run_id, refund)
        self.store.record(
            stored.tenant,
            stored.run.run_id,
            request_id,
            [*actors, REFUND_TOOL],
            "action.execute",
            f"order/{refund.order_id}",
            "completed",
        )
        done = stored.run.model_copy(update={"status": "completed", "receipt": receipt})
        return replace(stored, run=done)

    async def decide(
        self, user: User, run_id: str, decision: DecisionRequest, request_id: str
    ) -> ActionRun:
        stored = self._load(user.tenant, run_id)
        ruling = self.policy.approval(user, stored)
        if ruling.effect != "allow":
            raise PlatformError("forbidden", ruling.reason)
        run = stored.run
        if run.status != "waiting_for_approval" or run.proposal is None:
            raise PlatformError("already_decided", f"this run is {run.status}")
        if decision.proposal_hash != run.proposal_hash:
            raise PlatformError("proposal_changed", "approve the proposal you were shown")
        approver = Actor(kind="user", id=user.id)
        requester = Actor(kind="user", id=stored.requested_by)
        with self.store.transaction():
            self.store.record(
                user.tenant,
                run_id,
                request_id,
                [approver],
                "action.decide",
                f"order/{run.proposal.order_id}",
                decision.decision,
            )
            if decision.decision == "approve":
                stored = self._execute(stored, run.proposal, [requester, AGENT], request_id)
            else:
                update = {"status": "rejected", "reason": f"rejected by {user.id}"}
                stored = replace(stored, run=run.model_copy(update=update))
            self.store.save_run(stored)
        return stored.run

    def audit(self, user: User, run_id: str) -> list[AuditEvent]:
        self._require(user, "audit.read")
        return self.store.events(user.tenant, run_id)
