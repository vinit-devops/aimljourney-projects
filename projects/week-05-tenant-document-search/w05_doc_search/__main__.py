"""Command line entry point. Run `uv run python -m w05_doc_search --help`."""

import argparse
import asyncio
import os
import sys
import tempfile
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from .chunking import STRATEGIES
from .corpus import TENANTS, make_corpus, make_questions
from .database import ChunkRow, Document, migrate, open_engine
from .ingest import IngestService
from .search import Filter, Snapshot, Variant, graph_recall, hit_rate


@asynccontextmanager
async def workspace(path: Path | None = None) -> AsyncIterator[AsyncEngine]:
    """A migrated database, in a temporary folder unless a path is given."""
    with tempfile.TemporaryDirectory() as folder:
        engine = open_engine(path or Path(folder) / "documents.db")
        try:
            await migrate(engine)
            yield engine
        finally:
            await engine.dispose()


async def counts(engine: AsyncEngine) -> tuple[int, int]:
    async with engine.connect() as connection:
        documents = await connection.scalar(select(func.count()).select_from(Document))
        chunks = await connection.scalar(select(func.count()).select_from(ChunkRow))
    return documents or 0, chunks or 0


async def show_ingest(engine: AsyncEngine) -> None:
    corpus = make_corpus()
    service = IngestService(engine)
    first = Counter(r.status for r in await service.ingest_many(corpus))
    again = Counter(r.status for r in await service.ingest_many(corpus))
    print(f"  {len(corpus)} documents, first run: {dict(first)}, second run: {dict(again)}")
    base = corpus[0].model_dump()
    copy = base | {"source_id": "copied-file", "text": base["text"].upper() + "\n\n"}
    edited = base | {"source_id": "edited-file", "text": base["text"] + "One more line."}
    cases = {
        "same text, different case": copy,
        "one line added to a copy": edited,
        "same text, other tenant": base | {"tenant": "birchwood", "source_id": "copied-file"},
        "year is missing": {k: v for k, v in base.items() if k != "year"},
        "source changed": base | {"text": base["text"].replace("paid leave", "full-pay leave")},
    }
    for name, case in cases.items():
        result = await service.ingest(case)
        print(f"  {name:28}{result.status:11}{result.detail}")


async def show_rollback(engine: AsyncEngine) -> None:
    def fail(position: int) -> None:
        if position == 2:
            raise OSError("disk full")

    service = IngestService(engine, before_chunk=fail)
    document = make_corpus()[1]
    before = await counts(engine)
    for name, change in (
        ("new document", {"source_id": "new-file", "text": document.text + "New."}),
        ("replacement", {"text": document.text + "Changed."}),
    ):
        try:
            await service.ingest(document.model_copy(update=change))
        except OSError as exc:
            state = "unchanged" if await counts(engine) == before else "CHANGED"
            print(f"  {name:14}failed at chunk 3 of 4 ({exc}); documents and chunks {state}")


async def vector_state(engine: AsyncEngine) -> tuple[str, int]:
    query = "SELECT typeof(vector), sum(length(CAST(vector AS BLOB))) FROM chunks"
    async with engine.connect() as connection:
        kind, size = (await connection.execute(text(query))).one()
    return str(kind), int(size)


async def fingerprint(engine: AsyncEngine) -> list[tuple[object, ...]]:
    async with engine.connect() as connection:
        rows = await connection.execute(text("SELECT * FROM chunks ORDER BY id"))
        return [tuple(v for _, v in sorted(row._asdict().items())) for row in rows]


async def show_migration(engine: AsyncEngine) -> None:
    before = await fingerprint(engine)
    print("  version 2: vectors stored as {}, {:,} bytes".format(*await vector_state(engine)))
    for target in (1, 2):
        for step in await migrate(engine, target):
            kind, size = await vector_state(engine)
            print(f"  migrated {step}: vectors stored as {kind}, {size:,} bytes")
    same = await fingerprint(engine) == before
    print(f"  every chunk identical after going back and forth: {'yes' if same else 'NO'}")


async def show_chunking() -> None:
    print(f"  {'':12}{'chunks':>8}{'direct questions':>18}{'paraphrases':>13}")
    for name in STRATEGIES:
        async with workspace() as engine:
            await IngestService(engine, name).ingest_many(make_corpus())
            snapshots = {t: await Snapshot.load(engine, t) for t in TENANTS}
            rates = [hit_rate(snapshots, make_questions(w)) for w in ("question", "paraphrase")]
            _, chunks = await counts(engine)
        print(f"  {name:12}{chunks:>8,}{rates[0]:>18.0%}{rates[1]:>13.0%}")


async def show_graph(engine: AsyncEngine, widths: list[int], k: int = 10) -> None:
    everything = await Snapshot.load(engine, None)
    texts = [q.text for w in ("question", "paraphrase") for q in make_questions(w)]
    distinct = len(everything.graph()[1])
    print(f"  {len(everything.hits):,} chunks, {distinct} distinct vectors, {len(texts)} queries")
    print(f"  {f'top {k}':42}{'recall':>8}{'comparisons':>13}")
    print(f"  {'exact, distinct vectors':42}{1:>8.1%}{distinct:>13,}")
    runs: list[tuple[str, Variant, int]] = [(f"graph, width {w}", "standard", w) for w in widths]
    runs.append((f"graph, width {widths[-1]}, only nearest links", "nearest", widths[-1]))
    runs.append((f"graph, width {widths[-1]}, copies left in", "copies", widths[-1]))
    for name, variant, width in runs:
        recall, comparisons = graph_recall(everything, texts, k, width, variant)
        print(f"  {name:42}{recall:>8.1%}{comparisons:>13,}")


async def show_filters(engine: AsyncEngine) -> None:
    query, tenant = "How many visitors may a host bring to Ghent each day?", "cobalt"
    where = Filter(department="security", year_from=2024)
    shared = (await Snapshot.load(engine, None)).approximate(query, 10)
    after = [
        h
        for h in shared
        if h.tenant == tenant and h.department == where.department and h.year >= 2024
    ]
    before = (await Snapshot.load(engine, tenant, where)).exact(query, 10)
    print(f"  search everyone, then filter: {len(after)} of 10 results left")
    print(f"  filter in SQL, then search:   {len(before)} of 10 results")


async def demo() -> None:
    async with workspace() as engine:
        print("1. Ingestion")
        await show_ingest(engine)
        print("\n2. A failure halfway through a write")
        await show_rollback(engine)
        print("\n3. A schema migration, back and forward")
        await show_migration(engine)
        print("\n4. Chunking: share of 24 questions answered inside the top 5 chunks")
        await show_chunking()
        print("\n5. Exact search against a navigable graph")
        await show_graph(engine, [10, 20, 40, 80])
        print("\n6. Where the filter goes: one tenant, security documents, 2024 or later")
        await show_filters(engine)


async def search(query: str, tenant: str, department: str | None, strategy: str) -> None:
    async with workspace() as engine:
        await IngestService(engine, strategy).ingest_many(make_corpus())
        snapshot = await Snapshot.load(engine, tenant, Filter(department))
        for hit in snapshot.exact(query, 3):
            print(f"{hit.source_id} [{hit.start}:{hit.end}] {' '.join(hit.text.split())}")


async def timing(widths: list[int]) -> None:
    """Measured on this machine. Pure Python makes the graph look slow at this size."""
    async with workspace() as engine:
        started = time.perf_counter()
        await IngestService(engine).ingest_many(make_corpus())
        print(f"ingest 312 documents   {time.perf_counter() - started:.2f} s")
        snapshot = await Snapshot.load(engine, None)
        started = time.perf_counter()
        snapshot.graph()
        print(f"build the graph        {time.perf_counter() - started:.2f} s")
        texts = [q.text for q in make_questions("question")]
        runs = {"exact": lambda t: snapshot.exact(t, 10)}
        runs |= {f"graph {w}": lambda t, w=w: snapshot.approximate(t, 10, w) for w in widths}
        for name, run in runs.items():
            started = time.perf_counter()
            for query in texts:
                run(query)
            print(f"{name:22} {1000 * (time.perf_counter() - started) / len(texts):.2f} ms a query")


async def crash(path: Path) -> None:
    """End the process with no cleanup while a document is half written."""

    def die(position: int) -> None:
        if position == 2:
            os._exit(9)

    async with workspace(path) as engine:
        corpus = make_corpus()
        await IngestService(engine).ingest(corpus[0])
        await IngestService(engine, before_chunk=die).ingest(corpus[1])


async def crash_and_reopen() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "crash.db"
        process = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "w05_doc_search", "crash-child", str(path)),
            cwd=Path(__file__).parent.parent,  # So the child finds this package from anywhere.
        )
        code = await process.wait()
        async with workspace(path) as engine:
            documents, chunks = await counts(engine)
            result = await IngestService(engine).ingest(make_corpus()[1])
        print(f"Child process exited with code {code} while writing its second document")
        print(f"After reopening: {documents} document and {chunks} chunks, all from the first")
        print(f"Trying the second document again: {result.status}, {result.detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w05_doc_search", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run all six parts")
    find = commands.add_parser("search", help="search one tenant's documents")
    find.add_argument("query")
    find.add_argument("--tenant", choices=list(TENANTS), default=TENANTS[0])
    find.add_argument("--department")
    find.add_argument("--strategy", choices=list(STRATEGIES), default="sections")
    recall = commands.add_parser("recall", help="compare graph widths with exact search")
    recall.add_argument("--widths", default="10,20,40,80,160")
    clock = commands.add_parser("timing", help="measure real times on this machine")
    clock.add_argument("--widths", default="10,40")
    commands.add_parser("crash", help="kill a process in the middle of a write, then reopen")
    commands.add_parser("crash-child").add_argument("path", type=Path)
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                asyncio.run(demo())
            case "search":
                asyncio.run(search(args.query, args.tenant, args.department, args.strategy))
            case "recall":

                async def recall_only() -> None:
                    async with workspace() as engine:
                        await IngestService(engine).ingest_many(make_corpus())
                        await show_graph(engine, [int(w) for w in args.widths.split(",")])

                asyncio.run(recall_only())
            case "timing":
                asyncio.run(timing([int(w) for w in args.widths.split(",")]))
            case "crash":
                asyncio.run(crash_and_reopen())
            case _:
                asyncio.run(crash(args.path))
    except ValueError as exc:
        print(f"Cannot run this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
