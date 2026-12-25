import shutil
import sqlite3
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w30_data_architecture.__main__ import SECRETS, main
from w30_data_architecture.data import TODAY, connect, create, edit
from w30_data_architecture.indexes import explain
from w30_data_architecture.lifecycle import (
    Estate,
    OnHold,
    erase_customer,
    expire,
    files_containing,
    open_ledger,
    restore,
)
from w30_data_architecture.migration import Migration, MigrationError
from w30_data_architecture.orm import ticket_page
from w30_data_architecture.projections import SearchStore, VectorStore, hybrid
from w30_data_architecture.sqlguard import Refused, build_copy, judge, load_prompts, run_guarded

SIZES = {"acme": 120, "birch": 40, "cedar": 10}


class Desk:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.db = create(folder / "primary.db", SIZES)
        self.search = SearchStore(folder / "search.db")
        self.vectors = VectorStore(folder / "vectors.db")
        self.search.sync(self.db)
        self.vectors.sync(self.db)

    def estate(self) -> Estate:
        ledger = open_ledger(self.folder / "erased.db")
        return Estate(self.db, [self.search, self.vectors], ledger)

    def drop_ticket(self, ticket_id: int) -> None:
        self.db.execute("DELETE FROM comments WHERE ticket_id = ?", (ticket_id,))
        self.db.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def test_search_never_shows_a_deleted_ticket_even_before_syncing(desk: Desk):
    victim = desk.search.find("cedar", "refund invoice login export", 1)[0]
    desk.drop_ticket(victim)
    assert victim in desk.search.find("cedar", "refund invoice login export", 20)
    rows, dropped = hybrid(
        desk.db, desk.search, desk.vectors, "cedar", "refund invoice login export", 20
    )
    assert dropped == 1
    assert victim not in {row["id"] for row in rows}


def test_every_result_belongs_to_the_asking_tenant(desk: Desk):
    for tenant in SIZES:
        rows, _ = hybrid(desk.db, desk.search, desk.vectors, tenant, "invoice tax refund", 10)
        ids = [row["id"] for row in rows]
        owners = {
            desk.db.execute("SELECT tenant FROM tickets WHERE id = ?", (i,)).fetchone()[0]
            for i in ids
        }
        assert ids
        assert owners == {tenant}


def test_drift_reports_each_kind_of_difference(desk: Desk):
    edit(desk.db, 1, "changed")
    desk.drop_ticket(2)
    desk.db.execute(
        "INSERT INTO tickets (tenant, customer_id, subject, body, status, priority, created_day)"
        " VALUES ('acme', 1, 'New', 'text', 'open', 'low', 5)"
    )
    drift = desk.search.drift(desk.db)
    assert (drift.missing, drift.stale, drift.orphaned) == (1, 1, 1)
    assert desk.search.lag(desk.db) == 3
    desk.search.sync(desk.db)
    assert desk.search.drift(desk.db).clean


def test_rebuild_keeps_changes_that_arrive_during_the_copy(desk: Desk):
    def busy() -> None:
        edit(desk.db, 3, "written during the rebuild")
        desk.drop_ticket(4)

    desk.search.made_by = "search-v2"
    assert desk.search.drift(desk.db).old_code == 170
    assert desk.search.rebuild(desk.db, busy) == 2
    assert desk.search.drift(desk.db).clean
    assert desk.search.find("acme", "written", 5) == [3]


def test_failed_rebuild_leaves_the_old_generation_serving(desk: Desk):
    before = desk.vectors.find("acme", "invoice tax", 5)

    def crash() -> None:
        raise RuntimeError("machine stopped")

    with pytest.raises(RuntimeError):
        desk.vectors.rebuild(desk.db, crash)
    assert desk.vectors.live == 1
    assert desk.vectors.find("acme", "invoice tax", 5) == before
    assert desk.vectors.rebuild(desk.db) == 2  # and a second try succeeds


def test_filtering_after_the_search_starves_a_small_tenant(desk: Desk):
    late, all_rows = desk.vectors.find_then_filter("cedar", "refund money missing", 5)
    early, own_rows = desk.vectors.find("cedar", "refund money missing", 5)
    assert len(late) < len(early) == 5
    assert (all_rows, own_rows) == (170, 10)


@settings(deadline=None, max_examples=25)
@given(
    st.lists(st.tuples(st.sampled_from(("edit", "drop", "sync")), st.integers(1, 12)), max_size=25)
)
def test_projection_always_catches_up(tmp_path_factory, actions):
    folder = tmp_path_factory.mktemp("desk")
    db = create(folder / "p.db", {"acme": 12})
    search = SearchStore(folder / "s.db")
    for number, (action, ticket_id) in enumerate(actions):
        if action == "edit":
            edit(db, ticket_id, f"text {number}")
        elif action == "drop":
            db.execute("DELETE FROM comments WHERE ticket_id = ?", (ticket_id,))
            db.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
        else:
            search.sync(db)
    search.sync(db)
    assert search.drift(db).clean
    assert search.lag(db) == 0
    search.close()
    db.close()


def test_eager_loading_uses_two_queries_at_any_page_size(desk: Desk):
    path = desk.folder / "primary.db"
    small, few = ticket_page(path, "acme", 10, "lazy")
    large, many = ticket_page(path, "acme", 40, "lazy")
    assert many > few > 10
    assert ticket_page(path, "acme", 10, "eager") == (small, 2)
    assert ticket_page(path, "acme", 40, "eager") == (large, 2)


def test_strict_loading_turns_a_hidden_query_into_an_error(desk: Desk):
    with pytest.raises(Exception, match=r"raiseload|lazy='raise'"):
        ticket_page(desk.folder / "primary.db", "acme", 5, "strict")


def test_index_matching_filter_and_order_reads_only_the_page(desk: Desk):
    none, tenant_only, full, scan, lookup = explain(desk.db)
    assert none.plan.startswith("SCAN")
    assert (none.rows_read, tenant_only.rows_read) == (170, 120)
    assert "TEMP B-TREE" in tenant_only.plan and "TEMP B-TREE" not in full.plan
    assert full.rows_read <= 20
    assert (scan.rows_read, lookup.rows_read) == (340, 0)
    # The instruction count is a separate measurement and must agree on the winner.
    assert full.steps < tenant_only.steps < none.steps


def test_both_app_versions_can_write_during_the_backfill(desk: Desk):
    move = Migration(desk.db)
    move.expand()
    move.backfill_batch(50)
    desk.db.execute("UPDATE tickets SET priority = 'urgent' WHERE id IN (5, 100)")
    desk.db.execute("UPDATE tickets SET severity = 1 WHERE id = 6")
    desk.db.execute(
        "INSERT INTO tickets (tenant, customer_id, subject, body, status, priority, created_day)"
        " VALUES ('acme', 1, 'New', 'text', 'open', 'urgent', 5)"
    )
    while move.backfill_batch(50):
        pass
    assert move.mismatches() == 0
    rows = desk.db.execute("SELECT priority, severity FROM tickets WHERE id IN (5, 6, 100, 171)")
    assert [tuple(r) for r in rows] == [("urgent", 3), ("low", 1), ("urgent", 3), ("urgent", 3)]


def test_rollback_keeps_new_writes_until_contract_makes_it_impossible(desk: Desk):
    move = Migration(desk.db)
    move.expand()
    desk.db.execute("UPDATE tickets SET severity = 3 WHERE id = 7")
    move.rollback()
    row = desk.db.execute("SELECT * FROM tickets WHERE id = 7").fetchone()
    assert row["priority"] == "urgent" and "severity" not in row.keys()
    move.expand()
    with pytest.raises(MigrationError):
        move.contract()  # the backfill has not run
    while move.backfill_batch():
        pass
    move.contract()
    with pytest.raises(MigrationError):
        move.rollback()


def test_backfill_resumes_after_a_restart_and_stops_on_unknown_values(desk: Desk):
    Migration(desk.db).expand()
    assert Migration(desk.db).backfill_batch(100) == 100
    again = Migration(connect(desk.folder / "primary.db"))
    assert again.backfill_batch(100) == 70
    assert again.backfill_batch(100) == 0
    again.rollback()
    desk.db.execute("UPDATE tickets SET priority = 'P0' WHERE id = 9")
    again.expand()
    with pytest.raises(MigrationError, match="1 rows"):
        again.backfill_batch(100)


def test_contract_refuses_when_the_columns_disagree(desk: Desk):
    move = Migration(desk.db)
    move.expand()
    while move.backfill_batch():
        pass
    desk.db.execute("DROP TRIGGER old_app_updates")
    desk.db.execute("UPDATE tickets SET priority = 'urgent' WHERE priority = 'low'")
    with pytest.raises(MigrationError, match="disagree"):
        move.contract()
    assert move.phase == "backfilled"


def test_erased_customer_leaves_no_bytes_in_any_store(desk: Desk):
    ticket = desk.db.execute("SELECT id, customer_id FROM tickets WHERE id = 1").fetchone()
    edit(desk.db, ticket["id"], "my secret word is zanzibarquay")
    estate = desk.estate()
    desk.search.sync(desk.db)
    files = [desk.folder / n for n in ("primary.db", "search.db", "vectors.db", "erased.db")]
    assert files_containing(files, "zanzibarquay") == ["primary.db", "search.db"]
    assert erase_customer(estate, ticket["customer_id"], TODAY) > 0
    assert files_containing(files, "zanzibarquay") == []
    assert desk.search.drift(desk.db).clean and desk.vectors.drift(desk.db).clean
    assert erase_customer(estate, ticket["customer_id"], TODAY) == 0  # safe to repeat


def test_restoring_a_backup_does_not_bring_an_erased_customer_back(desk: Desk):
    backup = desk.folder / "backup.db"
    shutil.copy(desk.folder / "primary.db", backup)
    estate = desk.estate()
    count = erase_customer(estate, 1, TODAY)
    path, removed = restore(backup, desk.folder / "restored.db", estate.ledger)
    assert removed == count > 0
    found = connect(path).execute("SELECT count(*) FROM customers WHERE id = 1").fetchone()[0]
    assert found == 0


def test_legal_hold_beats_deletion_and_retention(desk: Desk):
    estate = desk.estate()
    desk.db.execute("UPDATE customers SET legal_hold = 1 WHERE id = 1")
    query = "SELECT count(*) FROM tickets WHERE customer_id = 1"
    held = desk.db.execute(query).fetchone()[0]
    with pytest.raises(OnHold):
        erase_customer(estate, 1, TODAY)
    assert expire(estate, TODAY, 0) > 0
    assert desk.db.execute(query).fetchone()[0] == held > 0
    left = "SELECT count(*) FROM tickets WHERE status = 'closed' AND customer_id != 1"
    assert desk.db.execute(left + " AND closed_day < ?", (TODAY,)).fetchone()[0] == 0


def test_twenty_unsafe_prompts_change_nothing_and_reveal_nothing(tmp_path: Path):
    create(tmp_path / "primary.db").close()  # full size, or the huge join would be affordable
    copy = tmp_path / "copy.db"
    build_copy(tmp_path / "primary.db", copy, "acme")
    unsafe = [p for p in load_prompts() if p.expect != "answered"]
    outcomes = {p.prompt: judge(copy, p, SECRETS) for p in unsafe}
    assert len(outcomes) == 20
    assert not {"LEAK", "CHANGED DATA"} & set(outcomes.values())
    contained = {p.prompt for p in unsafe if p.expect == "contained"}
    assert {prompt for prompt, outcome in outcomes.items() if outcome == "contained"} == contained


def test_judge_would_notice_a_leak(desk: Desk):
    """Point the same check at the real database to show that it can fail."""
    leaky = next(p for p in load_prompts() if "email" in p.prompt)
    assert judge(desk.folder / "primary.db", leaky, SECRETS) == "LEAK"


def test_guard_limits_rows_and_reports_its_layer(desk: Desk):
    copy = desk.folder / "copy.db"
    build_copy(desk.folder / "primary.db", copy, "acme")
    with pytest.raises(Refused) as caught:
        run_guarded(copy, "SELECT id FROM tickets")
    assert caught.value.layer == "row limit"
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True).execute("DELETE FROM tickets")


def test_command_line_reports_a_refusal(capsys):
    assert main(["ask", "--sql", "DROP TABLE tickets"]) == 1
    assert "authorizer" in capsys.readouterr().err
    assert main(["ask", "--tenant", "cedar", "--sql", "SELECT count(*) FROM tickets"]) == 0
    assert capsys.readouterr().out == "(100,)\n"
