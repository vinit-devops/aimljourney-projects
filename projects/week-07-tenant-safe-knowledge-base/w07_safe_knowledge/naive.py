"""Two common designs that look safe and leak. Used only by the `leak` experiment."""

from .contracts import Authority
from .index import Index, tokenize
from .repository import bm25


def filter_after_ranking(index: Index, authority: Authority, query: str, limit: int) -> list[str]:
    """Rank everyone's chunks, cut to the limit, then hide what the caller can't read.

    The text stays hidden, but the caller sees how many results went missing.
    """
    ranked = _rank_everything(index, query)[:limit]
    allowed = _allowed(index, authority)
    return [doc_id for tenant, doc_id, _ in ranked if (tenant, doc_id) in allowed]


def filter_before_global_scores(
    index: Index, authority: Authority, query: str
) -> list[tuple[str, float]]:
    """Filter first, but score with word statistics from every tenant's documents."""
    allowed = _allowed(index, authority)
    ranked = _rank_everything(index, query)
    return [(doc_id, score) for tenant, doc_id, score in ranked if (tenant, doc_id) in allowed]


def _rank_everything(index: Index, query: str) -> list[tuple[str, str, float]]:
    total, average = index.db.execute("SELECT count(*), avg(length) FROM chunks").fetchone()
    scores: dict[tuple[str, str], float] = {}
    for term in sorted(set(tokenize(query))):
        rows = index.db.execute(
            """SELECT c.tenant, c.doc_id, t.tf, c.length FROM terms t
               JOIN chunks c USING (chunk_id) WHERE t.term = ?""",
            (term,),
        ).fetchall()
        for tenant, doc_id, tf, length in rows:
            key = (tenant, doc_id)
            scores[key] = scores.get(key, 0.0) + bm25(tf, length, average, len(rows), total)
    return [(*key, scores[key]) for key in sorted(scores, key=lambda k: (-scores[k], k))]


def _allowed(index: Index, authority: Authority) -> set[tuple[str, str]]:
    """This filter is correct. Where it runs, and what was counted before it, is the problem."""
    tenant = authority.caller.tenant
    readable = {
        doc_id
        for doc_id, label in index.db.execute(
            "SELECT DISTINCT doc_id, label FROM chunks WHERE tenant = ?", (tenant,)
        )
        if label in authority.labels
    }
    granted: dict[str, set[str]] = {"allow": set(), "deny": set()}
    for doc_id, principal, effect in index.db.execute(
        "SELECT doc_id, principal, effect FROM acl WHERE tenant = ?", (tenant,)
    ):
        if principal in authority.principals:
            granted[effect].add(doc_id)
    return {(tenant, d) for d in readable & granted["allow"] - granted["deny"]}
