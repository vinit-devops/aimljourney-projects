import asyncio

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from w05_doc_search.__main__ import counts, crash_and_reopen, fingerprint, main, workspace
from w05_doc_search.chunking import STRATEGIES, fixed
from w05_doc_search.corpus import TENANTS, make_corpus, make_questions
from w05_doc_search.database import MIGRATIONS, migrate, open_engine, schema_version
from w05_doc_search.embed import embed, similarities
from w05_doc_search.graph import Graph
from w05_doc_search.ingest import IngestService
from w05_doc_search.search import Filter, Snapshot, graph_recall, hit_rate

CORPUS = make_corpus()
DOC = CORPUS[0]


def in_database(body):
    """Run `body(engine)` against a fresh migrated database."""

    async def go():
        async with workspace() as engine:
            return await body(engine)

    return asyncio.run(go())


@pytest.fixture(scope="module")
def loaded():
    """Every tenant's snapshot, plus one that mixes all tenants."""

    async def body(engine):
        await IngestService(engine).ingest_many(CORPUS)
        return {t: await Snapshot.load(engine, t) for t in (*TENANTS, None)}

    return in_database(body)


def test_corpus_has_more_than_300_valid_documents():
    assert len(CORPUS) == 312
    assert len({(d.tenant, d.source_id) for d in CORPUS}) == 312
    documents = {(d.tenant, d.source_id): d.text for d in CORPUS}
    for q in make_questions("question"):
        assert q.answer in documents[q.tenant, q.source_id]


@given(st.text(max_size=400))
def test_chunks_are_exact_slices_that_cover_all_visible_text(source):
    for cut in STRATEGIES.values():
        chunks = cut(source)
        covered = set()
        for chunk in chunks:
            assert source[chunk.start : chunk.end] == chunk.text
            covered.update(range(chunk.start, chunk.end))
        assert all(i in covered or c.isspace() for i, c in enumerate(source))


def test_overlap_must_leave_room_to_move_forward():
    with pytest.raises(ValueError, match="overlap"):
        fixed("text", size=10, overlap=10)


def test_embeddings_reward_spelling_and_miss_meaning():
    birth = embed("paid leave after a birth")
    assert birth @ embed("leaves paid after births") > 0.4
    assert abs(birth @ embed("time off when my baby arrives")) < 0.25


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({}, "unchanged"),
        ({"source_id": "copy", "text": DOC.text.upper()}, "duplicate"),
        ({"source_id": "copy", "tenant": "cobalt"}, "stored"),
        ({"text": DOC.text + "More."}, "updated"),
        ({"title": "New title"}, "updated"),
        ({"year": 1066}, "rejected"),
        ({"source_id": "../../etc"}, "rejected"),
        ({"owner": "me"}, "rejected"),
    ],
)
def test_second_ingest_is_classified(change, status):
    async def body(engine):
        service = IngestService(engine)
        assert (await service.ingest(DOC)).status == "stored"
        return (await service.ingest(DOC.model_dump() | change)).status

    assert in_database(body) == status


def test_update_replaces_old_chunks():
    async def body(engine):
        service = IngestService(engine)
        await service.ingest(DOC)
        await service.ingest(DOC.model_copy(update={"text": "Short replacement text here."}))
        snapshot = await Snapshot.load(engine, DOC.tenant)
        return await counts(engine), [h.text for h in snapshot.hits]

    assert in_database(body) == ((1, 1), ["Short replacement text here."])


@pytest.mark.parametrize("position", [0, 1, 3])
def test_failed_ingest_leaves_no_half_document(position):
    def fail(now):
        if now == position:
            raise OSError("disk full")

    async def body(engine):
        await IngestService(engine).ingest(DOC)
        before = await fingerprint(engine)
        broken = IngestService(engine, before_chunk=fail)
        for document in (DOC.model_copy(update={"text": DOC.text + "Changed."}), CORPUS[1]):
            with pytest.raises(OSError, match="disk full"):
                await broken.ingest(document)
            assert await fingerprint(engine) == before
        assert await counts(engine) == (1, 4)
        assert (await IngestService(engine).ingest(CORPUS[1])).status == "stored"

    in_database(body)


def test_killed_process_leaves_no_half_document(capsys):
    asyncio.run(crash_and_reopen())
    out = capsys.readouterr().out
    assert "exited with code 9" in out
    assert "1 document and 4 chunks" in out
    assert "stored, 4 chunks" in out


def test_two_writers_racing_on_one_file_store_it_once(tmp_path):
    async def go():
        engines = [open_engine(tmp_path / "shared.db") for _ in range(2)]
        await migrate(engines[0])
        copies = [DOC.model_copy(update={"source_id": f"copy-{i}"}) for i in range(8)]
        jobs = [IngestService(engines[i % 2]).ingest(c) for i, c in enumerate(copies)]
        results = await asyncio.gather(*jobs)
        total = await counts(engines[0])
        for engine in engines:
            await engine.dispose()
        return sorted(r.status for r in results), total

    assert asyncio.run(go()) == (["duplicate"] * 7 + ["stored"], (1, 4))


def test_database_refuses_a_duplicate_when_the_application_check_is_missing(monkeypatch):
    async def finds_nothing(*_):
        return None

    async def body(engine):
        await IngestService(engine).ingest(DOC)
        monkeypatch.setattr(IngestService, "_find", finds_nothing)
        result = await IngestService(engine).ingest(DOC.model_copy(update={"source_id": "copy"}))
        return result.status, await counts(engine)

    assert in_database(body) == ("duplicate", (1, 4))


def test_migration_goes_back_and_forward_without_losing_a_bit():
    async def body(engine):
        await IngestService(engine).ingest_many(CORPUS[:20])
        before = await fingerprint(engine)
        await migrate(engine, 1)
        async with engine.connect() as connection:
            kind = await connection.scalar(text("SELECT typeof(vector) FROM chunks"))
        assert kind == "text"
        with pytest.raises(RuntimeError, match="version 1, this code needs 2"):
            await IngestService(engine).ingest(DOC)
        await migrate(engine, 2)
        assert await fingerprint(engine) == before

    in_database(body)


def test_failed_migration_rolls_back_the_table_change(monkeypatch):
    up, down = MIGRATIONS[2]

    async def finish_then_fail(connection):
        await down(connection)
        raise RuntimeError("power cut")

    monkeypatch.setitem(MIGRATIONS, 2, (up, finish_then_fail))

    async def body(engine):
        await IngestService(engine).ingest_many(CORPUS[:5])
        before = await fingerprint(engine)
        with pytest.raises(RuntimeError, match="power cut"):
            await migrate(engine, 1)
        assert await schema_version(engine) == 2
        assert await fingerprint(engine) == before

    in_database(body)


def test_tenant_filter_applies_to_every_result(loaded):
    for tenant in TENANTS:
        assert {h.tenant for h in loaded[tenant].exact("travel meals", 100)} == {tenant}


def test_metadata_filters_are_applied_before_ranking():
    async def body(engine):
        await IngestService(engine).ingest_many(CORPUS)
        where = Filter(department="finance", year_from=2023)
        return (await Snapshot.load(engine, "acorn", where)).exact("lost laptop", 10)

    hits = in_database(body)
    assert len(hits) == 10
    assert all(h.department == "finance" and h.year >= 2023 for h in hits)


def test_hits_point_back_to_the_source_text(loaded):
    sources = {(d.tenant, d.source_id): d.text for d in CORPUS}
    for hit in loaded[None].exact("How do I report a stolen laptop?", 20):
        assert sources[hit.tenant, hit.source_id][hit.start : hit.end] == hit.text


def test_direct_questions_work_and_paraphrases_mostly_fail(loaded):
    assert hit_rate(loaded, make_questions("question")) >= 0.9
    assert hit_rate(loaded, make_questions("paraphrase")) <= 0.4


@settings(max_examples=25, deadline=None)
@given(st.integers(1, 60), st.integers(1, 10), st.integers(0, 99))
def test_wide_graph_search_matches_exact_search_on_small_random_sets(count, k, seed):
    rng = np.random.default_rng(seed)
    points = rng.normal(size=(count + 1, 16))
    points /= np.linalg.norm(points, axis=1, keepdims=True)
    vectors, query = points[1:].astype(np.float32), points[0].astype(np.float32)
    graph = Graph(vectors, links=16, build_width=60)
    found = graph.search(query, k, width=60 + k)
    assert found == np.argsort(-similarities(vectors, query), kind="stable")[:k].tolist()


def test_graph_trades_recall_for_fewer_comparisons(loaded):
    texts = [q.text for q in make_questions("question")]
    everything = loaded[None]
    narrow, wide = (graph_recall(everything, texts, 10, w) for w in (10, 80))
    assert narrow[0] < wide[0] and narrow[1] < wide[1] < len(everything.graph()[1])
    assert wide[0] > 0.9


def test_copies_and_nearest_only_links_break_the_graph(loaded):
    texts = [q.text for q in make_questions("question")]
    standard = graph_recall(loaded[None], texts, 10, 80)[0]
    assert graph_recall(loaded[None], texts, 10, 80, "copies")[0] < standard - 0.2
    assert graph_recall(loaded[None], texts, 10, 80, "nearest")[0] < standard - 0.2


def test_empty_index_and_bad_width():
    graph = Graph(np.zeros((0, 4), dtype=np.float32))
    assert graph.search(np.zeros(4, dtype=np.float32), 3, 10) == []
    with pytest.raises(ValueError, match="width"):
        graph.search(np.zeros(4, dtype=np.float32), 5, 2)


def test_cli_returns_hits_for_one_tenant(capsys):
    assert main(["search", "report a stolen laptop in Ghent", "--tenant", "birchwood"]) == 0
    assert "laptop-loss-ghent" in capsys.readouterr().out
    assert main(["recall", "--widths", "5"]) == 2
