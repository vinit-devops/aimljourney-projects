import sqlite3
from collections.abc import Iterator
from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w07_safe_knowledge.__main__ import knowledge_base, main
from w07_safe_knowledge.boundary import scoped
from w07_safe_knowledge.contracts import AccessDenied, Caller, Document
from w07_safe_knowledge.experiments import attacks, lag, leak
from w07_safe_knowledge.index import Index, chunk_spans, relay
from w07_safe_knowledge.repository import KnowledgeSession, verify
from w07_safe_knowledge.source import Source

ALICE = Caller("acorn-bikes", "alice", "analyst")
BOB = Caller("acorn-bikes", "bob", "help-desk")


@pytest.fixture
def stores() -> Iterator[tuple[Source, Index]]:
    with knowledge_base() as (source, index, _):
        yield source, index


def ask(stores: tuple[Source, Index], caller: Caller) -> KnowledgeSession:
    return KnowledgeSession(*stores, caller)


def doc(**changes: object) -> Document:
    base = {"id": "note", "title": "Note", "label": "internal", "allow": ["group:staff"]}
    return Document.model_validate({**base, "text": "A zebra note.", **changes})


def test_every_attack_is_refused_or_empty(stores):
    results = attacks(*stores)
    assert len(results) >= 15
    assert [a.name for a in results if a.leaked] == []


def test_allowed_callers_still_get_answers(stores):
    assert ask(stores, ALICE).read("pay-bands")[0].label == "restricted"
    assert ask(stores, BOB).read("frame-spec")
    dana = ask(stores, Caller("brindle-bank", "dana", "help-desk"))
    assert dana.search("transfers held for review")[0].doc_id == "fraud-rules"
    rows = ask(stores, ALICE).sql("SELECT DISTINCT doc_id FROM my_chunks ORDER BY doc_id")
    assert [r["doc_id"] for r in rows] == [
        "handbook",
        "layoff-plan",
        "parental-leave",
        "pay-bands",
        "store-hours",
    ]


def test_authority_is_the_intersection_of_tenant_user_and_agent(stores):
    source, _ = stores
    wide = source.authorize(ALICE, "docs:search")
    narrow = source.authorize(Caller("acorn-bikes", "alice", "help-desk"), "docs:search")
    assert wide.labels - narrow.labels == {"restricted"}
    assert wide.actions - narrow.actions == {"docs:sql"}
    # Bob has no SQL right of his own, so borrowing a stronger agent gains him nothing.
    with pytest.raises(AccessDenied):
        source.authorize(Caller("acorn-bikes", "bob", "analyst"), "docs:sql")


def test_nested_groups_and_cycles_resolve(stores):
    source, _ = stores
    source.db.execute("INSERT INTO members VALUES ('acorn-bikes', 'contractors', 'group:staff')")
    principals = source.authorize(Caller("acorn-bikes", "carol", "help-desk"), "docs:read")
    assert principals.principals == {
        "user:carol",
        "group:contractors",
        "group:engineering",
        "group:staff",
    }


def test_missing_and_forbidden_documents_look_the_same(stores):
    messages = []
    for doc_id in ("pay-bands", "no-such-document", "fraud-rules"):
        with pytest.raises(AccessDenied) as error:
            ask(stores, BOB).read(doc_id)
        messages.append(str(error.value))
    assert len(set(messages)) == 1


def test_forged_view_name_cannot_reach_the_base_table(stores):
    """SQLite tells the authorizer the CTE's name, so trusting "my_chunks" would leak."""
    source, index = stores
    authority = source.authorize(ALICE, "docs:sql")
    with scoped(index.path, authority) as db:
        for name in ("my_chunks", "policy_", "my_terms"):
            with pytest.raises(AccessDenied):
                db.rows(f"WITH {name} AS (SELECT * FROM main.chunks) SELECT * FROM {name}")


def test_refused_sql_does_not_reveal_hidden_names(stores):
    with pytest.raises(AccessDenied) as error:
        ask(stores, ALICE).sql("SELECT * FROM chunks")
    assert str(error.value) == "query refused"


def test_runaway_sql_is_stopped(stores):
    joins = ", ".join(f"my_terms t{n}" for n in range(6))
    with pytest.raises(AccessDenied):
        ask(stores, ALICE).sql(f"SELECT count(*) FROM {joins}")


def test_widened_access_reaches_a_cached_search(stores):
    source, index = stores
    assert ask(stores, BOB).search("canaryquartz") == []
    plan = source.snapshot("acorn-bikes", "layoff-plan").document
    source.save(
        "acorn-bikes", plan.model_copy(update={"allow": ["group:staff"], "label": "internal"})
    )
    relay(source, index)
    assert ask(stores, BOB).search("canaryquartz")[0].version == 2


def test_narrowed_access_applies_before_the_index_catches_up(stores):
    source, index = stores
    guide = source.snapshot("acorn-bikes", "on-call").document
    assert ask(stores, BOB).search("alerts")
    source.save("acorn-bikes", guide.model_copy(update={"allow": ["group:hr"]}))
    assert ask(stores, BOB).search("alerts") == []  # the relay hasn't run
    detail = source.db.execute("SELECT detail FROM audit ORDER BY seq DESC").fetchone()[0]
    assert '"withheld": ["on-call@v1' in detail
    relay(source, index)
    assert ask(stores, ALICE).search("alerts")[0].version == 2


def test_leaving_a_group_applies_to_a_cached_search(stores):
    source, _ = stores
    assert ask(stores, BOB).search("alerts") == ask(stores, BOB).search("alerts")
    source.remove_member("acorn-bikes", "engineering", "user:bob")
    assert ask(stores, BOB).search("alerts") == []


def test_deletion_removes_every_copy_and_the_bytes():
    with knowledge_base() as (source, index, root):
        ask((source, index), ALICE).search("canaryquartz")
        assert all(index.copies("acorn-bikes", "layoff-plan").values())
        source.delete("acorn-bikes", "layoff-plan")
        assert ask((source, index), ALICE).search("canaryquartz") == []
        relay(source, index)
        assert not any(index.copies("acorn-bikes", "layoff-plan").values())
        assert not [p.name for p in root.iterdir() if b"canaryquartz" in p.read_bytes()]


def test_late_write_cannot_undo_a_deletion(stores):
    source, index = stores
    old = source.snapshot("acorn-bikes", "layoff-plan")
    source.delete("acorn-bikes", "layoff-plan")
    relay(source, index)
    assert index.apply(old) is False
    assert index.copies("acorn-bikes", "layoff-plan")["chunks"] == 0


def test_slow_search_cannot_cache_text_after_a_deletion(stores):
    source, index = stores
    epoch = index.epoch("acorn-bikes")
    source.delete("acorn-bikes", "layoff-plan")
    relay(source, index)
    assert index.store("key", "acorn-bikes", epoch, "[]") is False
    assert index.cached("key") is None


def test_crash_between_index_and_outbox_is_repeated_safely(stores, monkeypatch):
    source, index = stores
    source.save("acorn-bikes", doc())
    real_apply = index.apply

    def apply_then_crash(snapshot):
        real_apply(snapshot)
        raise RuntimeError("process died")

    monkeypatch.setattr(index, "apply", apply_then_crash)
    with pytest.raises(RuntimeError):
        relay(source, index)
    monkeypatch.undo()
    assert relay(source, index) == 1  # still pending, so it is delivered again
    assert index.copies("acorn-bikes", "note")["chunks"] == 1


def test_document_and_outbox_row_are_saved_together(stores):
    source, _ = stores
    source.db.execute("DROP TABLE outbox")
    with pytest.raises(sqlite3.OperationalError):
        source.save("acorn-bikes", doc())
    assert source.current("acorn-bikes", ["note"]) == {}


def test_provenance_can_be_checked_and_goes_out_of_date(stores):
    source, _ = stores
    hit = ask(stores, ALICE).search("parental leave")[0]
    assert verify(source, hit)
    original = source.snapshot("acorn-bikes", hit.doc_id).document
    source.save("acorn-bikes", original.model_copy(update={"text": "Changed."}))
    assert not verify(source, hit)


def test_audit_names_user_and_agent_without_text(stores):
    source, _ = stores
    ask(stores, ALICE).search("canaryquartz")
    row = source.db.execute("SELECT * FROM audit ORDER BY seq DESC").fetchone()
    assert (row["user"], row["agent"]) == ("alice", "analyst")
    assert "layoff-plan@v1" in row["detail"]
    assert "canaryquartz" not in row["detail"]


@pytest.mark.parametrize("hidden", [0, 1, 4])
def test_scores_leak_hidden_documents_unless_statistics_are_scoped(stores, hidden):
    report = leak(*stores, foreign_documents=hidden)
    assert report.guess_from_global_score == hidden
    assert report.shown_before - report.shown_after == min(hidden, report.asked_for)
    assert report.scoped_score_before == report.scoped_score_after


def test_lagging_index_never_serves_outdated_text(stores):
    report = lag(*stores, changes=40, batch=1)
    assert report.withheld > 0
    assert report.returned > 0
    assert report.served_wrongly == 0


@given(st.text(alphabet="ab .!?\n", max_size=600))
def test_chunks_cover_all_text_in_order(text):
    spans = chunk_spans(text)
    assert "".join("".join(text[a:b].split()) for a, b in spans) == "".join(text.split())
    assert all(a[1] <= b[0] for a, b in pairwise(spans))


PRINCIPALS = ["user:alice", "user:bob", "group:hr", "group:engineering", "group:staff"]


@settings(max_examples=25, deadline=None)
@given(
    allow=st.sets(st.sampled_from(PRINCIPALS)),
    deny=st.sets(st.sampled_from(PRINCIPALS)),
    user=st.sampled_from(["alice", "bob", "carol"]),
)
def test_boundary_agrees_with_a_plain_access_check(allow, deny, user):
    with knowledge_base() as (source, index, _):
        source.save("acorn-bikes", doc(allow=sorted(allow), deny=sorted(deny)))
        relay(source, index)
        caller = Caller("acorn-bikes", user, "help-desk")
        mine = {
            "alice": {"user:alice", "group:hr", "group:staff"},
            "bob": {"user:bob", "group:engineering", "group:staff"},
            "carol": {"group:engineering", "group:staff"},
        }[user]
        expected = bool(mine & allow) and not mine & deny
        assert bool(KnowledgeSession(source, index, caller).search("zebra")) is expected


def test_command_line_refuses_an_unknown_user(capsys):
    assert main(["search", "travel", "--user", "mallory"]) == 1
    assert "not allowed" in capsys.readouterr().err
