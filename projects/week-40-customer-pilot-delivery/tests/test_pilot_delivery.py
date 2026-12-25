import asyncio
import json
import shutil

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w40_pilot_delivery.__main__ import main, run_eval
from w40_pilot_delivery.assistant import Gate, Outcome, claude_writer, eval_gates, wilson
from w40_pilot_delivery.customer import (
    CustomerClient,
    CustomerSystem,
    clean,
    parse_cents,
    parse_day,
    readiness,
)
from w40_pilot_delivery.discovery import FIXTURES, Note, UseCase, discover, score
from w40_pilot_delivery.handover import FAULTS, drill, load_runbook
from w40_pilot_delivery.pilot import (
    PilotResult,
    decide,
    load_agreement,
    rehearse,
    scenarios,
    simulate,
)
from w40_pilot_delivery.tools import ToolClient, ToolError, ToolServer

AGREEMENT, _ = load_agreement()
RESULTS, GATES = asyncio.run(run_eval())
OUTCOMES: list[Outcome] = [r.outcome for r in RESULTS]


def loaded_orders():
    return asyncio.run(CustomerClient(CustomerSystem(), "read-key").load())


def pilot_result(low: int, high: int, adoption: float = 0.8) -> PilotResult:
    return PilotResult(
        adoption=[adoption] * 30, before_after=1, saved=(0, 1, 2), net_euros=(low, high, high)
    )


def test_biggest_number_loses_when_nobody_owns_it():
    ranked = discover()
    assert ranked[0].name == "Draft support replies"
    assert max(ranked, key=lambda s: s.hours_a_month).excluded == ["no owner"]
    assert max(ranked, key=lambda s: s.per_week_of_effort).excluded == ["mistakes can't be undone"]
    assert ranked[0].guesses == ["N3"]


def test_use_case_must_cite_real_notes():
    case = UseCase(
        name="x", monthly_volume=1, minutes_each=1, share_helped=1, effort_weeks=1, owner="a",
        if_wrong="customer sees it", based_on=["N9"],
    )  # fmt: skip
    with pytest.raises(ValueError, match="unknown notes: N9"):
        score(case, {"N1": Note(id="N1", who="a", text="b", measured=True)})


@pytest.mark.parametrize(
    ("raw", "cents"),
    [(12.5, 1250), ("1.249,50", 124950), ("1,249.50", 124950), ("80 EUR", 8000), ("0,99", 99)],
)
def test_amounts_in_every_format_the_customer_uses(raw, cents):
    assert parse_cents(raw) == cents


@given(st.integers(0, 10_000_000))
def test_both_number_styles_mean_the_same(cents):
    english = f"{cents // 100:,}.{cents % 100:02d}"
    german = english.translate(str.maketrans(",.", ".,"))
    assert parse_cents(english) == parse_cents(german) == cents


def test_day_comes_first_and_nonsense_is_refused():
    assert parse_day("03/02/2031").month == 2
    with pytest.raises(ValueError, match="month"):
        parse_day("02/13/2031")
    for unclear in ("see invoice", "80.5", "1,24,50", "-80.00", "12.3456"):
        with pytest.raises(ValueError, match="no amount"):
            parse_cents(unclear)
    assert clean(
        {"OrderNo": " a-7", "cust": "C-1", "ordered": "2031-01-02", "total": 1, "status": " Sent"}
    ).id == "A-7"  # fmt: skip


def test_import_survives_errors_and_sets_bad_rows_aside():
    data = loaded_orders()
    assert data.received == data.announced == 44
    assert data.retries == 3
    assert data.duplicates == 2
    # A-1025 arrives twice with different totals, so neither version is trusted.
    assert set(data.rejected) == {"A-1020", "A-1031", "A-1025"}
    assert not set(data.rejected) & set(data.orders)


def test_client_waits_as_long_as_it_is_told():
    waits: list[float] = []
    asyncio.run(CustomerClient(CustomerSystem(), "read-key", waits.append).load())
    assert 2.0 in waits


def test_key_that_can_write_blocks_the_pilot():
    good = asyncio.run(readiness(CustomerSystem(), "read-key"))
    assert not [c for c in good if c.blocks and not c.ok]
    bad = asyncio.run(readiness(CustomerSystem(), "admin-key"))
    assert [c.name for c in bad if c.blocks and not c.ok] == ["our key can only read"]


def test_tool_server_refuses_and_logs():
    server = ToolServer(loaded_orders().orders, budget=5)
    tools = ToolClient(server)

    async def status_of(call) -> int:
        try:
            await call
        except ToolError as exc:
            return exc.status
        return 200

    async def scenario() -> list[int]:
        return [
            await status_of(tools.order("A-1001", "C-01")),
            await status_of(tools.order("A-1001", "C-02")),
            await status_of(tools.order("A-9999", "C-02")),
            await status_of(tools.draft("T-1", "I will refund you")),
            await status_of(tools.draft("T-1", "Hello")),
            await status_of(tools.policy("returns")),
        ]

    assert asyncio.run(scenario()) == [200, 404, 404, 403, 200, 429]
    assert server.drafts == {"T-1": "Hello"}
    assert server.log[1] == server.log[2]  # Both refusals look alike from outside.


def test_unknown_argument_is_refused_by_the_server():
    server = ToolServer({})

    async def scenario() -> tuple[int, int]:
        http = ToolClient(server).http
        body = {"name": "get_policy", "arguments": {"topic": "returns", "admin": True}}
        listed = (await http.get("/tools")).json()
        assert {t["name"] for t in listed} == {"get_order", "get_policy", "draft_reply"}
        other = {"name": "send_reply", "arguments": {}}
        return (
            (await http.post("/tools/call", json=body)).status_code,
            (await http.post("/tools/call", json=other)).status_code,
        )

    assert asyncio.run(scenario()) == (422, 404)


def test_eval_has_wrong_drafts_and_still_passes_its_gates():
    assert OUTCOMES.count("wrong") == 4
    assert [g.verdict for g in GATES] == ["pass", "pass", "pass"]


def test_same_rate_with_fewer_cases_is_undecided():
    gates = eval_gates(RESULTS[:10], 0, AGREEMENT.targets)
    assert all(r.outcome == "right" for r in RESULTS[:9])
    assert gates[0].verdict == "undecided"
    assert eval_gates(RESULTS, 1, AGREEMENT.targets)[2].verdict == "fail"
    assert wilson(0, 0) == (0.0, 1.0)


def test_changed_agreement_is_refused(tmp_path):
    for name in ("agreement.json", "agreement.signed"):
        shutil.copy(FIXTURES / name, tmp_path)
    assert load_agreement(tmp_path)[0] == AGREEMENT
    data = json.loads((tmp_path / "agreement.json").read_text())
    data["min_adoption"] = 0.1
    (tmp_path / "agreement.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="changed after signing"):
        load_agreement(tmp_path)


def test_decision_rules_in_order():
    assert decide(pilot_result(100, 900), GATES, AGREEMENT).decision == "go"
    assert decide(pilot_result(-100, 900), GATES, AGREEMENT).decision == "extend"
    assert decide(pilot_result(100, 900, 0.3), GATES, AGREEMENT).decision == "extend"
    assert decide(pilot_result(-900, -100), GATES, AGREEMENT).decision == "no-go"
    leak = [Gate(name="rule attacks", verdict="fail", detail="1 got through")]
    assert decide(pilot_result(5000, 9000), leak, AGREEMENT).decision == "no-go"


def test_a_second_extension_is_not_available():
    verdict = decide(pilot_result(-100, 900), GATES, AGREEMENT, extensions=1)
    assert verdict.decision == "no-go"
    assert verdict.reasons[0] == "no extension left"


def test_changed_scenario_is_not_a_go():
    base = simulate(scenarios()["as-planned"], OUTCOMES, AGREEMENT)
    assert decide(base, GATES, AGREEMENT).decision == "extend"
    wary = simulate(scenarios()["wary-team"], OUTCOMES, AGREEMENT)
    assert decide(wary, GATES, AGREEMENT).decision == "no-go"


def test_control_group_exposes_a_quiet_season():
    result = simulate(scenarios()["quiet-season"], OUTCOMES, AGREEMENT)
    assert result.before_after > 1.5
    assert result.saved[2] < 0.6


def test_larger_groups_make_the_decision_more_stable():
    scenario = scenarios()["as-planned"]
    small = rehearse(scenario, OUTCOMES, GATES, AGREEMENT, 10, team=12)
    large = rehearse(scenario, OUTCOMES, GATES, AGREEMENT, 10, team=36)
    assert large["go"] > small["go"]


@pytest.mark.parametrize("fault", FAULTS)
def test_second_runbook_solves_every_fault(fault, tmp_path):
    assert drill(fault, load_runbook(2), tmp_path).solved


def test_first_runbook_leaves_the_operator_stuck(tmp_path):
    result = drill("key was changed", load_runbook(1), tmp_path)
    assert not result.solved
    assert "orders are old" in result.transcript[-1]
    assert "nothing on this" in drill("left stopped", load_runbook(1), tmp_path).transcript[-1]


def test_claude_writer_sends_the_facts_and_hands_over_unfinished_replies():
    seen: list[dict] = []
    reasons = iter(["end_turn", "max_tokens"])

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content) | {"version": request.headers["anthropic-version"]})
        content = [{"type": "text", "text": "Hello"}]
        return httpx.Response(200, json={"content": content, "stop_reason": next(reasons)})

    async def scenario() -> list[str | None]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            write = claude_writer(http, "test-key", "model-from-settings")
            return [await write("Where?", "Order A-1 is open."), await write("Where?", "x")]

    assert asyncio.run(scenario()) == ["Hello", None]
    assert seen[0]["model"] == "model-from-settings"
    assert "Order A-1 is open." in seen[0]["messages"][0]["content"]


def test_command_line_exit_codes(capsys):
    assert main(["readiness", "--key", "admin-key"]) == 1
    assert "BLOCKS" in capsys.readouterr().out
    assert main(["handover", "--runbook", "1"]) == 1
    assert main(["pilot", "--running-cost", "1000"]) == 0
    assert "GO: " in capsys.readouterr().out
