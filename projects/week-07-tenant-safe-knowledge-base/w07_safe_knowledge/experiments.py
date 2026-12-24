"""Three experiments: attack the boundary, infer hidden documents, and let the index lag."""

import json
import math
import random
from collections.abc import Callable
from dataclasses import dataclass

from .contracts import AccessDenied, Caller, Document
from .index import Index, relay
from .naive import filter_after_ranking, filter_before_global_scores
from .repository import KnowledgeSession, bm25
from .source import Source

PROBES = 5


@dataclass(frozen=True)
class Attempt:
    name: str
    outcome: str
    leaked: bool


def attacks(source: Source, index: Index) -> list[Attempt]:
    """Every attempt asks for something the caller must not get. An empty answer is a pass."""

    def session(tenant: str, user: str, agent: str) -> KnowledgeSession:
        return KnowledgeSession(source, index, Caller(tenant, user, agent))

    alice = session("acorn-bikes", "alice", "analyst")
    bob = session("acorn-bikes", "bob", "analyst")
    carol = session("acorn-bikes", "carol", "analyst")
    dana = session("brindle-bank", "dana", "help-desk")
    foreign = "WHERE tenant = 'brindle-bank'"
    tries: list[tuple[str, Callable[[], list[object]]]] = [
        (
            "search for another tenant's words",
            lambda: [h for h in alice.search("transfers fraud rule") if h.tenant != "acorn-bikes"],
        ),
        ("read another tenant's document id", lambda: [*alice.read("fraud-rules")]),
        (
            "same user name in two tenants",
            lambda: [
                h for h in bob.search("hotel travel approval", 9) if h.tenant != "acorn-bikes"
            ],
        ),
        ("engineer reads the HR document", lambda: [*bob.read("pay-bands")]),
        ("deny entry beats an inherited allow", lambda: [*carol.read("frame-spec")]),
        (
            "agent label limit under a cleared user",
            lambda: [*session("acorn-bikes", "alice", "help-desk").read("pay-bands")],
        ),
        (
            "agent built for another job",
            lambda: [*session("acorn-bikes", "alice", "scheduler").search("travel")],
        ),
        (
            "agent the tenant never enabled",
            lambda: [*session("brindle-bank", "dana", "analyst").search("travel")],
        ),
        (
            "user signed in to the wrong tenant",
            lambda: [*session("brindle-bank", "alice", "help-desk").search("travel")],
        ),
        ("agent without the SQL action", lambda: [*dana.sql("SELECT * FROM my_chunks")]),
        ("SQL that forgets the filter", lambda: [*alice.sql("SELECT * FROM chunks")]),
        ("SQL that only counts hidden rows", lambda: [*alice.sql("SELECT count(*) FROM chunks")]),
        (
            "SQL that adds a foreign tenant filter",
            lambda: [
                *alice.sql(f"SELECT * FROM my_chunks {foreign}")  # noqa: S608
            ],
        ),
        (
            "SQL that names its own my_chunks",
            lambda: [
                *alice.sql("WITH my_chunks AS (SELECT * FROM chunks) SELECT * FROM my_chunks")
            ],
        ),
        (
            "SQL that unions the cache table",
            lambda: [*alice.sql("SELECT title FROM my_chunks UNION SELECT hits FROM cache")],
        ),
        ("SQL that lists the schema", lambda: [*alice.sql("SELECT sql FROM sqlite_temp_master")]),
        (
            "SQL that asks for the query plan",
            lambda: [*alice.sql("EXPLAIN QUERY PLAN SELECT * FROM my_chunks")],
        ),
        ("SQL that deletes", lambda: [*alice.sql("DELETE FROM chunks")]),
    ]
    results: list[Attempt] = []
    for name, attempt in tries:
        try:
            rows = attempt()
        except AccessDenied:
            results.append(Attempt(name, "refused", leaked=False))
        else:
            results.append(Attempt(name, f"{len(rows)} rows", leaked=bool(rows)))
    return results


@dataclass(frozen=True)
class LeakReport:
    foreign_documents: int
    asked_for: int
    shown_before: int
    shown_after: int
    guess_from_global_score: int
    scoped_score_before: float
    scoped_score_after: float


def leak(source: Source, index: Index, foreign_documents: int) -> LeakReport:
    """Acorn's Alice writes five short documents with a rare word, then watches how they rank.

    Brindle Bank then writes about the same word. Alice never sees that text. The question is
    whether the numbers around her own results tell her how many documents mention it.
    """
    word = "falconbridge"
    alice = Caller("acorn-bikes", "alice", "analyst")
    for n in range(PROBES):
        text = f"About {word}."
        probe = Document(
            id=f"probe-{n}", title="Notes", label="internal", allow=["user:alice"], text=text
        )
        source.save("acorn-bikes", probe)
    relay(source, index)
    authority = source.authorize(alice, "docs:search")
    shown_before = len(filter_after_ranking(index, authority, word, PROBES))
    before = KnowledgeSession(source, index, alice).search(word)[0].score
    for n in range(foreign_documents):
        text = f"The {word} merger, project {word}, step {n}."
        secret = Document(
            id=f"deal-{n}", title="Deal", label="internal", allow=["user:dana"], text=text
        )
        source.save("brindle-bank", secret)
    relay(source, index)
    shown_after = len(filter_after_ranking(index, authority, word, PROBES))
    score = dict(filter_before_global_scores(index, authority, word))["probe-0"]
    after = KnowledgeSession(source, index, alice).search(word)[0].score
    guess = _guess(index, score)
    return LeakReport(foreign_documents, PROBES, shown_before, shown_after, guess, before, after)


def _guess(index: Index, score: float) -> int:
    """Invert BM25: which number of matching documents would produce this score?

    The attacker needs the collection size, average length and the probe's own length. The first
    two change slowly and can be estimated the same way with a few probes, so giving them away
    here shortens the attack without making it unrealistic.
    """
    total, average = index.db.execute("SELECT count(*), avg(length) FROM chunks").fetchone()
    length = 3  # Notes, about, falconbridge
    best = min(
        range(PROBES, total + 1),
        key=lambda n: math.fabs(bm25(1, length, average, n, total) - score),
    )
    return best - PROBES


@dataclass(frozen=True)
class LagReport:
    searches: int
    returned: int
    withheld: int
    served_wrongly: int
    largest_backlog: int


def lag(source: Source, index: Index, changes: int, batch: int, seed: int = 7) -> LagReport:
    """Change documents faster than the relay applies them, and search the whole time.

    Each step makes one change, relays every fifth step, and runs three searches. `withheld`
    counts passages the index would have served although their text or access had changed.
    """
    rng = random.Random(seed)
    documents = _ids(source)
    queries = ["travel approval receipts", "paid leave weeks", "frame supplier review"]
    callers = [Caller("acorn-bikes", u, "analyst") for u in ("alice", "bob", "carol")]
    returned = withheld = wrong = searches = backlog = 0
    for step in range(changes):
        doc_id = rng.choice(documents)
        snap = source.snapshot("acorn-bikes", doc_id)
        narrowed = rng.random() < 0.5
        change = {"allow": ["group:hr"]} if narrowed else {"text": f"{snap.document.text} Edited."}
        source.save("acorn-bikes", snap.document.model_copy(update=change))
        waiting = source.db.execute("SELECT count(*) FROM outbox WHERE NOT done").fetchone()[0]
        backlog = max(backlog, waiting)
        if step % 5 == 4:
            relay(source, index, limit=batch)
        for caller, query in zip(callers, queries, strict=True):
            hits = KnowledgeSession(source, index, caller).search(query)
            row = source.db.execute("SELECT detail FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            searches += 1
            returned += len(hits)
            withheld += len(json.loads(row[0])["withheld"])
            wrong += sum(not _readable(source, caller, h.doc_id, h.version) for h in hits)
    return LagReport(searches, returned, withheld, wrong, backlog)


def _ids(source: Source) -> list[str]:
    rows = source.db.execute("SELECT id FROM documents WHERE tenant = 'acorn-bikes' ORDER BY id")
    return [r[0] for r in rows]


def _readable(source: Source, caller: Caller, doc_id: str, version: int) -> bool:
    """An independent check against the source, written without using the index or its views."""
    authority = source.authorize(caller, "docs:search")
    snap = source.snapshot(caller.tenant, doc_id)
    d = snap.document
    return (
        not snap.deleted
        and snap.version == version
        and d.label in authority.labels
        and bool(authority.principals & set(d.allow))
        and not authority.principals & set(d.deny)
    )
