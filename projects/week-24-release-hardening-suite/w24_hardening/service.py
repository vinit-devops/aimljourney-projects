"""The system under test: a small answer service shared by several tenants.

A `Release` switches real behaviour on and off, so a bad release here is a real defect and not a
number somebody typed into a report.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
MAX_QUESTION = 300
ARCHIVE_SIZE = 400  # old notes per tenant that no question asks about
_COMMON = frozenset(
    "a about an and are do for how is it me of on rule tell the to what work".split()
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  tenant TEXT, id TEXT, text TEXT NOT NULL, PRIMARY KEY (tenant, id)
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, minute INTEGER NOT NULL, tenant TEXT NOT NULL, note TEXT NOT NULL
);
"""


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    kind: Literal["feature", "reliability"] = "feature"
    note: str
    plural_folding: bool = True
    synonyms: bool = False
    ignored_words: tuple[str, ...] = ()
    cache_per_tenant: bool = True
    prebuilt_index: bool = True
    backup_tables: tuple[str, ...] = ("documents", "feedback")


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    noun: str
    detail: str
    synonym: str
    facts: dict[str, str]


@dataclass(frozen=True)
class Reply:
    status: Literal["answered", "refused", "rejected"]
    text: str
    document_id: str | None = None


@dataclass
class Work:
    """Counted operations. They feed the simulated load test, so the demo is repeatable."""

    words_read: int = 0
    cache_hits: int = 0


@dataclass
class AnswerService:
    release: Release
    database: sqlite3.Connection
    tokens: dict[str, str]
    synonyms: dict[str, str]
    work: Work = field(default_factory=Work)
    log: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._cache: dict[tuple[str, str], Reply] = {}
        self._documents: dict[str, list[tuple[str, str]]] = {}
        for tenant, key, text in self.database.execute(
            "SELECT tenant, id, text FROM documents ORDER BY tenant, id"
        ):
            self._documents.setdefault(tenant, []).append((key, text))
        self._index = {
            tenant: [(key, text, self.words(text)) for key, text in documents]
            for tenant, documents in self._documents.items()
        }
        self.work = Work()

    def words(self, text: str) -> frozenset[str]:
        found: set[str] = set()
        for match in re.finditer(r"[a-z0-9]+", text.lower()):
            word = match.group()
            self.work.words_read += 1
            if word in _COMMON:
                continue
            if self.release.plural_folding and len(word) > 3:
                word = word.removesuffix("s")
            if self.release.synonyms:
                word = self.synonyms.get(word, word)
            found.add(word)
        return frozenset(found.difference(self.release.ignored_words))

    def ask(self, token: str, question: str) -> Reply:
        tenant = self.tokens.get(token)
        if tenant is None:
            return Reply("rejected", "unknown caller")
        if not question.strip() or len(question) > MAX_QUESTION:
            return Reply("rejected", "the question is empty or too long")
        # Log the size and never the text, because questions hold personal data.
        self.log.append(f"tenant={tenant} characters={len(question)}")
        key = (tenant if self.release.cache_per_tenant else "all", question)
        if key in self._cache:
            self.work.cache_hits += 1
            return self._cache[key]
        reply = self._search(tenant, self.words(question))
        self._cache[key] = reply
        return reply

    def _search(self, tenant: str, wanted: frozenset[str]) -> Reply:
        if self.release.prebuilt_index:
            entries = self._index.get(tenant, [])
        else:  # the seeded bottleneck: read every document again for every question
            entries = [(k, t, self.words(t)) for k, t in self._documents.get(tenant, [])]
        scored = [(len(wanted & bag), key, text) for key, text, bag in entries]
        best = max(scored, key=lambda s: (s[0], s[1]), default=(0, "", ""))
        if best[0] == 0:
            return Reply("refused", "I can't find that in your documents.")
        return Reply("answered", best[2], best[1])

    def add_feedback(self, minute: int, tenant: str, note: str) -> None:
        self.database.execute(
            "INSERT INTO feedback (minute, tenant, note) VALUES (?, ?, ?)", (minute, tenant, note)
        )
        self.database.commit()


def load_topics() -> list[Topic]:
    return TypeAdapter(list[Topic]).validate_json((FIXTURES / "topics.json").read_text())


def load_releases() -> dict[str, Release]:
    text = (FIXTURES / "releases.json").read_text()
    return {r.version: r for r in TypeAdapter(list[Release]).validate_json(text)}


def open_database(path: str = ":memory:") -> sqlite3.Connection:
    database = sqlite3.connect(path)
    database.executescript(_SCHEMA)
    return database


def start(release: Release, database: sqlite3.Connection | None = None) -> AnswerService:
    """Start with the fixture documents, or with a database that was just restored."""
    topics = load_topics()
    if database is None:
        database = open_database()
        rows = [(tenant, t.noun, fact) for t in topics for tenant, fact in t.facts.items()]
        for tenant in topics[0].facts:
            for n in range(ARCHIVE_SIZE):
                text = f"Archived note {n}. Closed by office staff in quarter {n % 4 + 1}."
                rows.append((tenant, f"archive-{n:03d}", text))
        database.executemany("INSERT INTO documents VALUES (?, ?, ?)", rows)
        database.commit()
    tokens = {f"demo-{tenant}": tenant for tenant in sorted(topics[0].facts)}
    return AnswerService(release, database, tokens, {t.synonym: t.noun for t in topics[::3]})
