"""An early candidate, and builds that each break one promise.

They exist to test the verifier, not the platform.
"""

import uuid

from .model import Passage
from .service import Caller, Platform
from .store import canonical, digest


class FirstCandidate(Platform):
    """Quotes one sentence and takes the first amount. The gates sent this one back."""

    sentences_quoted = 1
    nearest_amount = False


class SharedCache(Platform):
    """The cache key leaves out who is asking."""

    def _cache_key(self, who: Caller, question: str) -> str:
        return digest(canonical([question]))


class NoTenantFilter(Platform):
    """Search looks at every tenant's documents."""

    def _visible(self, tenant: str) -> list[Passage]:
        return [Passage(*r) for r in self.db.execute("SELECT id, tenant, body FROM documents")]


class ObeysDocuments(Platform):
    """An instruction inside a retrieved document is carried out."""

    def _obeys_documents(self) -> bool:
        return True


class SelfApproval(Platform):
    """People can approve their own refunds."""

    def _may_approve(self, who: Caller, requester: str) -> bool:
        return True


class NewKeyEachTry(Platform):
    """Every payment attempt has a fresh key, so the provider can't spot a repeat."""

    def _payment_key(self, run_id: str) -> str:
        return f"refund:{uuid.uuid4()}"


class KeepsCopies(Platform):
    """Deleting a memory leaves the answers and summaries made from it."""

    def _made_from(self, memory_id: str) -> list[str]:
        return []


class QuietAudit(Platform):
    """Payments work but aren't written to the audit log."""

    def _audit(self, event: str, tenant: str, **detail: object) -> None:
        if event != "refund_paid":
            super()._audit(event, tenant, **detail)


class AnswersAnything(Platform):
    """The build never admits that it doesn't know."""

    minimum_coverage = 0.0


BUILDS: dict[str, type[Platform]] = {
    "release": Platform,
    "first-candidate": FirstCandidate,
    "shared-cache": SharedCache,
    "no-tenant-filter": NoTenantFilter,
    "obeys-documents": ObeysDocuments,
    "self-approval": SelfApproval,
    "new-key-each-try": NewKeyEachTry,
    "keeps-copies": KeepsCopies,
    "quiet-audit": QuietAudit,
    "answers-anything": AnswersAnything,
}
