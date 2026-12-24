"""Search one tenant's chunks, exactly or through the graph, with metadata filters."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Self

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from .corpus import Question
from .database import ChunkRow, Document
from .embed import DIMENSIONS, embed, similarities
from .graph import Graph

Variant = Literal["standard", "nearest", "copies"]


@dataclass(frozen=True)
class Hit:
    tenant: str
    source_id: str
    department: str
    year: int
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Filter:
    department: str | None = None
    year_from: int | None = None


class Snapshot:
    """An in-memory copy of matching chunks. Rebuild it after ingesting."""

    def __init__(self, hits: list[Hit], vectors: NDArray[np.float32]) -> None:
        self.hits, self.vectors = hits, vectors
        self._graphs: dict[str, tuple[Graph, list[list[int]]]] = {}

    @classmethod
    async def load(
        cls, engine: AsyncEngine, tenant: str | None, where: Filter | None = None
    ) -> Self:
        """`tenant=None` loads every tenant and exists only for the shared-index experiment."""
        query = select(ChunkRow, Document).join(Document, ChunkRow.document_id == Document.id)
        if tenant is not None:
            query = query.where(Document.tenant == tenant)
        if where and where.department:
            query = query.where(Document.department == where.department)
        if where and where.year_from:
            query = query.where(Document.year >= where.year_from)
        # Concurrent ingestion can store documents in any order, so sort by something stable.
        order = (Document.tenant, Document.source_id, ChunkRow.position)
        async with engine.connect() as connection:
            rows = (await connection.execute(query.order_by(*order))).mappings().all()
        hits = [Hit(**{name: row[name] for name in Hit.__dataclass_fields__}) for row in rows]
        raw = b"".join(row["vector"] for row in rows)
        return cls(hits, np.frombuffer(raw, dtype="<f4").reshape(-1, DIMENSIONS))

    def graph(self, variant: Variant = "standard") -> tuple[Graph, list[list[int]]]:
        """Build once. Returns the graph and, for each of its nodes, the rows it stands for.

        Identical paragraphs give identical vectors. Dozens of copies link only to each other and
        cut themselves off, so the standard graph indexes each distinct vector once.
        """
        if variant not in self._graphs:
            groups: dict[object, list[int]] = {}
            for i, vector in enumerate(self.vectors):
                groups.setdefault(i if variant == "copies" else vector.tobytes(), []).append(i)
            rows = list(groups.values())
            distinct = self.vectors[[r[0] for r in rows]]
            self._graphs[variant] = Graph(distinct, diverse=variant != "nearest"), rows
        return self._graphs[variant]

    def exact(self, text: str, k: int) -> list[Hit]:
        scores = similarities(self.vectors, embed(text))
        return [self.hits[i] for i in np.argsort(-scores, kind="stable")[:k]]

    def approximate(self, text: str, k: int, width: int = 32) -> list[Hit]:
        graph, rows = self.graph()
        found = graph.search(embed(text), k, max(width, k))
        return [self.hits[i] for node in found for i in rows[node]][:k]


def hit_rate(snapshots: dict[str, Snapshot], questions: Sequence[Question], k: int = 5) -> float:
    """Share of questions whose answer is inside one of the top k chunks of the right document."""
    found = 0
    for q in questions:
        hits = snapshots[q.tenant].exact(q.text, k)
        found += any(h.source_id == q.source_id and q.answer in h.text for h in hits)
    return found / len(questions)


def graph_recall(
    snapshot: Snapshot, texts: Sequence[str], k: int, width: int, variant: Variant = "standard"
) -> tuple[float, int]:
    """Share of the true top k vectors that the graph finds, and comparisons per query.

    A result counts when it scores at least as high as the true k-th neighbour. Comparing row
    numbers would punish a different but equally good answer.
    """
    (graph, _), good = snapshot.graph(variant), 0
    graph.comparisons = 0
    for text in texts:
        scores = similarities(graph.vectors, embed(text))
        limit = np.sort(scores)[-k]
        good += int((scores[graph.search(embed(text), k, width)] >= limit).sum())
    return good / (k * len(texts)), graph.comparisons // len(texts)
