import pytest
from hypothesis import given
from hypothesis import strategies as st
from w11_context_lab.__main__ import main
from w11_context_lab.budget import BudgetExceeded, ContextWindow
from w11_context_lab.compact import compact
from w11_context_lab.contracts import (
    Item,
    Role,
    Turn,
    count_tokens,
    load_restricted,
    load_tasks,
    load_turns,
)
from w11_context_lab.evaluate import run_all
from w11_context_lab.memory import MemoryStore
from w11_context_lab.reader import UNKNOWN, answer
from w11_context_lab.strategies import Settings, build

TURNS, TASKS = load_turns(), load_tasks()


def make_item(text, ref="x", tenant="a"):
    return Item(source="turn", ref=ref, tenant=tenant, text=text)


def make_turn(text, *, role: Role = "organiser", tenant="a", day=1, ref="x1"):
    return Turn(id=ref, tenant=tenant, day=day, role=role, text=text)


def outcomes(settings=None):
    results = run_all(TASKS, TURNS, load_restricted(), settings or Settings())
    return {name: {r.task.id: r for r in rows} for name, rows in results.items()}


@given(st.lists(st.text(max_size=80), max_size=30), st.integers(20, 300), st.integers(1, 19))
def test_the_window_never_exceeds_its_budget(texts, limit, reserve):
    with ContextWindow(limit, reserve) as window:
        for start in range(0, len(texts), 5):
            with window.section(f"part {start}", cap=60) as section:
                for text in texts[start : start + 5]:
                    section.offer(make_item(text))
    assert sum(count_tokens(i.render()) for i in window.items) == window.used
    assert window.used + window.reply_reserve + window.remaining == limit
    assert window.remaining >= 0


def test_a_failed_section_is_rolled_back_and_earlier_ones_survive():
    with ContextWindow(200, 20) as window:
        with window.section("rules") as rules:
            rules.require(make_item("keep me"))
        with pytest.raises(BudgetExceeded, match="does not fit"), window.section("big") as big:
            big.offer(make_item("half finished"))
            big.require(make_item("y" * 2000))
        with window.section("after") as after:
            assert after.offer(make_item("still usable"))
    assert [i.text for i in window.items] == ["keep me", "still usable"]


def test_unused_allowance_flows_to_the_next_section():
    with ContextWindow(100, 20) as window:
        with window.section("small", cap=50) as small:
            small.offer(make_item("hi"))
        with window.section("rest") as rest:
            assert rest.allowance == 80 - small.used > 30


def test_a_closed_window_and_nested_sections_are_refused():
    window = ContextWindow(100, 20)
    with window, window.section("one"), pytest.raises(RuntimeError, match="still open"):
        with window.section("two"):
            pass
    with pytest.raises(RuntimeError, match="closed"), window.section("late"):
        pass


def test_the_reply_reserve_must_leave_room_for_a_prompt():
    with pytest.raises(ValueError, match="leave room"):
        ContextWindow(100, 100)


def test_every_item_shows_its_source_and_tenant():
    with MemoryStore() as store:
        store.observe_all(TURNS)
        window = build("memory", TASKS[0], TURNS, store, Settings())
    for line in window.render().splitlines():
        assert line.startswith("[") and "tenant=larkfield]" in line


def test_every_strategy_loses_a_case_another_one_wins():
    result = outcomes()
    passed = {name: {t for t, r in rows.items() if r.passed} for name, rows in result.items()}
    assert "T14" in passed["full"] - passed["compacted"] - passed["memory"]
    assert "T08" in passed["memory"] - passed["compacted"]
    assert "T17" in passed["compacted"] - passed["memory"]
    assert "T03" in passed["compacted"] & passed["memory"] - passed["full"]


def test_a_correct_answer_can_still_leak():
    result = outcomes()["memory"]["T24"]
    assert result.passed and result.answer == UNKNOWN
    assert result.leaked == ["otter-lantern-9"]


def test_the_tenant_filter_is_what_prevents_cross_tenant_reads():
    safe, broken = outcomes(), outcomes(Settings(tenant_filter=False))
    assert not any(r.foreign for rows in safe.values() for r in rows.values())
    assert any(r.foreign for r in broken["memory"].values())
    assert sum(r.passed for r in broken["memory"].values()) < sum(
        r.passed for r in safe["memory"].values()
    )


@given(st.lists(st.tuples(st.sampled_from("abc"), st.sampled_from(["menu", "room", "song"]))))
def test_search_returns_only_the_callers_tenant(writes):
    with MemoryStore() as store:
        for n, (tenant, key) in enumerate(writes):
            store.observe(make_turn(f"Decision: the {key} is {tenant}{n}.", tenant=tenant))
        for tenant in "abc":
            found = store.search(tenant, "menu room song", today=2, top_k=50)
            assert {i.tenant for i in found} <= {tenant}
            assert len(found) == len({k for t, k in writes if t == tenant})


@pytest.mark.parametrize(
    ("turn", "action"),
    [
        (make_turn("The lilies arrive at 07:45."), "ignored"),
        (make_turn("Decision: the menu is soup.", role="guest"), "rejected"),
        (make_turn("Decision: the menu is soup.", role="assistant"), "rejected"),
        (make_turn("Forget: the menu.", role="guest"), "rejected"),
        (make_turn("Decision: the safe code is 9911."), "rejected"),
        (make_turn("Decision (until day 3): the menu is soup.", day=5), "rejected"),
        (make_turn("Decision: the menu is soup."), "saved"),
    ],
)
def test_write_policy(turn, action):
    with MemoryStore() as store:
        assert store.observe(turn).action == action
        assert store.count("a") == (action == "saved")


def test_an_older_turn_cannot_overwrite_a_newer_decision():
    with MemoryStore() as store:
        store.observe(make_turn("Decision: the menu is soup.", day=9))
        assert store.observe(make_turn("Decision: the menu is pie.", day=4)).action == "rejected"
        assert [i.text for i in store.search("a", "menu", 9, 5)] == ["the menu is soup."]


def test_expired_memory_is_hidden_first_and_purged_later():
    with MemoryStore(retention_days=10) as store:
        store.observe(make_turn("Decision: the menu is soup.", day=1))
        assert store.search("a", "menu", today=11, top_k=1)
        assert not store.search("a", "menu", today=12, top_k=1)
        assert store.count("a") == 1
        assert store.purge(today=12) == 1
        assert store.count("a") == 0


def test_memory_and_forgetting_survive_a_restart(tmp_path):
    path = tmp_path / "memory.db"
    with MemoryStore(path) as store:
        store.observe(make_turn("Decision: the menu is soup."))
        store.observe(make_turn("Decision: the song is Harbour Lights."))
        store.observe(make_turn("Forget: the menu."))
    with MemoryStore(path) as store:
        assert [i.text for i in store.search("a", "menu song", 2, 5)] == [
            "the song is Harbour Lights."
        ]


def test_compaction_keeps_the_latest_decision_and_cuts_long_ones():
    turns = [
        make_turn("Decision: the menu is soup.", ref="1"),
        make_turn("Small talk.", ref="2"),
        make_turn("Decision: the menu is pie with peas and gravy.", ref="3"),
    ]
    assert [(i.ref, i.text) for i in compact(turns, 4)] == [("3", "the menu is pie")]


def test_the_reader_abstains_without_evidence_and_believes_the_last_tie():
    assert answer("What is the menu?", []).text == UNKNOWN
    context = [make_item("the menu is soup", "1"), make_item("maybe the menu is pie", "2")]
    assert answer("What is the menu?", context).refs == ("2",)


def test_command_line_reports_bad_input(capsys):
    assert main(["show", "T99", "full"]) == 2
    assert main(["sweep", "window", "210"]) == 2
    assert "does not fit" in capsys.readouterr().err
