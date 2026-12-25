"""Keyword search over each tenant's documents. The tenant is an argument, never a filter."""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from .ports import Passage

_COMMON = frozenset(
    "a an and are at do does for how i in is it me my of on our the to what".split()
)


def words(text: str) -> set[str]:
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {w.removesuffix("s") for w in found if w not in _COMMON}


@dataclass(frozen=True)
class Document:
    tenant: str
    id: str
    version: int
    text: str


class KeywordRetrieval:
    def __init__(self, documents: Sequence[Document]) -> None:
        # Separate indexes per tenant: a forgotten filter cannot leak what isn't there.
        self._by_tenant: dict[str, list[Document]] = {}
        for document in documents:
            self._by_tenant.setdefault(document.tenant, []).append(document)

    def search(self, tenant: str, question: str, limit: int) -> list[Passage]:
        documents = self._by_tenant.get(tenant, [])
        wanted = words(question)
        bags = {d.id: words(d.text) for d in documents}

        def score(document: Document) -> float:
            shared = wanted & bags[document.id]
            # Sorted, because adding floats in set order would vary between runs.
            return sum(
                math.log(1 + len(documents) / sum(w in bag for bag in bags.values()))
                for w in sorted(shared)
            )

        ranked = sorted(documents, key=lambda d: (-score(d), d.id))
        return [Passage(d.id, d.version, d.text) for d in ranked[:limit] if score(d) > 0]
