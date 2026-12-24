"""The only way application code reads knowledge. Every method starts from a verified caller."""

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict

from .boundary import scoped
from .contracts import AccessDenied, Authority, Caller, Hit, digest
from .index import Index, tokenize
from .source import Source

K1, B = 1.2, 0.75


class KnowledgeSession:
    """Bound to one caller for its whole life. There is no method that takes a tenant id."""

    def __init__(self, source: Source, index: Index, caller: Caller) -> None:
        self._source, self._index, self._caller = source, index, caller

    def search(self, query: str, limit: int = 3) -> list[Hit]:
        authority = self._source.authorize(self._caller, "docs:search")
        raw = json.dumps([authority.fingerprint, tokenize(query), limit])
        key = hashlib.sha256(raw.encode()).hexdigest()
        cached = self._index.cached(key)
        if cached is not None:
            fresh, stale = self._still_current([Hit(**h) for h in json.loads(cached)])
            if not stale:
                self._audit("docs:search", fresh, [], "cache")
                return fresh
        epoch = self._index.epoch(self._caller.tenant)
        ranked = self._rank(authority, query)
        fresh, stale = self._still_current(ranked, limit)
        if not stale:
            # Results computed while the index was behind are correct but short-lived.
            saved = json.dumps([asdict(h) for h in fresh])
            self._index.store(key, self._caller.tenant, epoch, saved)
        self._audit("docs:search", fresh, stale, "index")
        return fresh

    def read(self, doc_id: str) -> list[Hit]:
        """Every passage of one document. Missing and forbidden raise the same error."""
        authority = self._source.authorize(self._caller, "docs:read")
        with scoped(self._index.path, authority) as db:
            rows = db.rows("SELECT * FROM my_chunks WHERE doc_id = ? ORDER BY start", (doc_id,))
        fresh, stale = self._still_current([self._hit(dict(r), 0.0) for r in rows])
        self._audit("docs:read", fresh, stale, "index")
        if not fresh:
            raise AccessDenied("not found or not allowed")
        return fresh

    def sql(self, statement: str) -> list[dict[str, object]]:
        """Run SQL written by an agent. The boundary decides what it can see, not the text.

        Rows skip the read-time version check, so they can be as old as the index.
        """
        authority = self._source.authorize(self._caller, "docs:sql")
        with scoped(self._index.path, authority) as db:
            return [dict(r) for r in db.rows(statement)]

    def _rank(self, authority: Authority, query: str) -> list[Hit]:
        """BM25 where every number, including document frequency, comes from visible rows only."""
        with scoped(self._index.path, authority) as db:
            total, average = db.rows("SELECT count(*), avg(length) FROM my_chunks")[0]
            scores: dict[int, float] = defaultdict(float)
            for term in sorted(set(tokenize(query))):
                rows = db.rows(
                    """SELECT t.chunk_id, t.tf, c.length FROM my_terms t
                       JOIN my_chunks c ON c.chunk_id = t.chunk_id WHERE t.term = ?""",
                    (term,),
                )
                for chunk_id, tf, length in rows:
                    scores[chunk_id] += bm25(tf, length, average, len(rows), total)
            best = sorted(scores, key=lambda c: (-scores[c], c))[:50]
            found = db.rows(
                "SELECT * FROM my_chunks WHERE chunk_id IN (SELECT value FROM json_each(?))",
                (json.dumps(best),),
            )
        by_id = {r["chunk_id"]: dict(r) for r in found}
        return [self._hit(by_id[c], scores[c]) for c in best]

    @staticmethod
    def _hit(row: dict[str, object], score: float) -> Hit:
        names = ("tenant", "doc_id", "version", "title", "label", "start", "end", "sha256", "text")
        return Hit(**{n: row[n] for n in names}, score=round(score, 6))  # type: ignore[arg-type]

    def _still_current(
        self, hits: list[Hit], limit: int | None = None
    ) -> tuple[list[Hit], list[Hit]]:
        """Compare each hit with the source. A different version means text or access changed."""
        versions = self._source.current(self._caller.tenant, [h.doc_id for h in hits])
        fresh: list[Hit] = []
        stale: list[Hit] = []
        for hit in hits:
            if limit is not None and len(fresh) == limit:
                break
            (fresh if versions.get(hit.doc_id) == hit.version else stale).append(hit)
        return fresh, stale

    def _audit(self, action: str, fresh: list[Hit], stale: list[Hit], origin: str) -> None:
        """The withheld list is for operators. Returning it to the caller would be a leak."""
        detail = {
            "from": origin,
            "returned": [h.citation for h in fresh],
            "withheld": [h.citation for h in stale],
        }
        self._source.record(self._caller, action, "ok", json.dumps(detail))


def bm25(tf: int, length: int, average: float, matching: int, total: int) -> float:
    idf = math.log(1 + (total - matching + 0.5) / (matching + 0.5))
    return idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / average))


def verify(source: Source, hit: Hit) -> bool:
    """Cut the cited span out of the source again and compare. This is what provenance buys."""
    if source.current(hit.tenant, [hit.doc_id]).get(hit.doc_id) != hit.version:
        return False
    text = source.snapshot(hit.tenant, hit.doc_id).document.text[hit.start : hit.end]
    return digest(text) == hit.sha256
