"""Validate, chunk, embed and store documents. A document is stored completely or not at all."""

import asyncio
import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from .chunking import STRATEGIES
from .corpus import DocumentIn
from .database import LATEST, ChunkRow, Document, schema_version
from .embed import embed

Status = Literal["stored", "updated", "unchanged", "duplicate", "rejected"]


@dataclass(frozen=True)
class Result:
    status: Status
    source_id: str
    detail: str = ""


def content_hash(text: str) -> str:
    """Ignore case and spacing, so a re-exported copy is still recognised."""
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


class IngestService:
    def __init__(
        self,
        engine: AsyncEngine,
        strategy: str = "sections",
        before_chunk: Callable[[int], None] | None = None,
        concurrency: int = 4,
    ) -> None:
        self.engine = engine
        self.cut = STRATEGIES[strategy]
        self.before_chunk = before_chunk  # A test hook, for failing halfway through a write.
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.slots = asyncio.Semaphore(concurrency)
        self.schema_checked = False

    async def _check_schema(self) -> None:
        """Refuse an old database at once instead of failing on some later statement."""
        if (found := await schema_version(self.engine)) != LATEST:
            raise RuntimeError(f"database is at version {found}, this code needs {LATEST}")
        self.schema_checked = True

    async def ingest(self, raw: DocumentIn | Mapping[str, object]) -> Result:
        try:
            doc = raw if isinstance(raw, DocumentIn) else DocumentIn.model_validate(raw)
        except ValidationError as exc:
            first = exc.errors()[0]
            name = str(raw.get("source_id", "unknown")) if isinstance(raw, Mapping) else "unknown"
            return Result("rejected", name, f"{first['loc'][0]}: {first['msg']}")
        if not self.schema_checked:
            await self._check_schema()
        # Slow work happens before the transaction, so the write lock is held only briefly.
        chunks = [(c, embed(c.text).tobytes()) for c in self.cut(doc.text)]
        digest = content_hash(doc.text)
        async with self.sessions() as session:
            try:
                async with session.begin():
                    await session.connection(execution_options={"write": True})
                    known = await self._find(session, doc, digest)
                    if isinstance(known, Result):
                        return known
                    row = known or Document(tenant=doc.tenant, source_id=doc.source_id, version=0)
                    row.title, row.department, row.year = doc.title, doc.department, doc.year
                    row.content_hash, row.version = digest, row.version + 1
                    session.add(row)
                    await session.flush()
                    await session.execute(delete(ChunkRow).where(ChunkRow.document_id == row.id))
                    for position, (chunk, vector) in enumerate(chunks):
                        if self.before_chunk:
                            self.before_chunk(position)
                        session.add(
                            ChunkRow(
                                document_id=row.id,
                                position=position,
                                start=chunk.start,
                                end=chunk.end,
                                text=chunk.text,
                                vector=vector,
                            )
                        )
                        await session.flush()
            except IntegrityError as exc:
                # Another writer got there first. The constraint decided, so report it plainly.
                return Result("duplicate", doc.source_id, f"constraint: {exc.orig}")
        return Result("updated" if known else "stored", doc.source_id, f"{len(chunks)} chunks")

    async def _find(
        self, session: AsyncSession, doc: DocumentIn, digest: str
    ) -> Document | Result | None:
        """Look only inside the tenant. A match elsewhere would reveal another tenant's file."""
        mine = select(Document).where(Document.tenant == doc.tenant)
        same_text = await session.scalar(mine.where(Document.content_hash == digest))
        same_source = await session.scalar(mine.where(Document.source_id == doc.source_id))
        if same_text and same_text is not same_source:
            return Result("duplicate", doc.source_id, f"same text as {same_text.source_id}")
        if same_source and same_text:
            same = (same_source.title, same_source.department, same_source.year)
            if same == (doc.title, doc.department, doc.year):
                return Result("unchanged", doc.source_id)
        return same_source

    async def ingest_many(self, documents: Iterable[DocumentIn]) -> list[Result]:
        async def one(document: DocumentIn) -> Result:
            async with self.slots:
                return await self.ingest(document)

        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(one(d)) for d in documents]
        return [t.result() for t in tasks]
