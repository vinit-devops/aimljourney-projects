import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w26_strategy_model.__main__ import NOW, main
from w26_strategy_model.contracts import (
    FIXTURES,
    Measurement,
    Portfolio,
    Range,
    load_evidence,
    load_portfolio,
)
from w26_strategy_model.documents import rfc, roadmap, runbook_gaps, runbooks
from w26_strategy_model.forecast import Draw, sample, summarise, weigh, whole
from w26_strategy_model.plan import Slot, decide, judge, load_in, make_plan, replan
from w26_strategy_model.risk import acceptable, committee, exposure, share_above

PORTFOLIO = load_portfolio()
EVIDENCE = load_evidence()
PLAN = make_plan(PORTFOLIO)


def measured(name: str, live: int, adoption: float) -> Measurement:
    return Measurement(initiative=name, months_live=live, adoption=adoption, source="test")


def test_adoption_is_half_way_at_the_half_way_month():
    draw = Draw(value=100, adoption=0.8, months_to_half=4)
    assert draw.using(4) == pytest.approx(0.4)
    assert draw.using(0) < 0.02 < 0.79 < draw.using(12) < 0.8


def test_forecast_matches_hand_arithmetic_without_uncertainty():
    flat = Range(low=1, likely=1, high=1)
    item = PORTFOLIO.initiative("gateway").model_copy(
        update={
            "value": Range(low=50, likely=50, high=50),
            "adoption": flat,
            "months_to_half": flat,
        }
    )
    result = whole(PORTFOLIO, item, launch=24, extra_cost=5, seed=1)  # one live month, half used
    expected = 50 * 0.5 - 3 - 10 - 2 * 2 * 10 - 5
    assert result.p10 == result.p90 == pytest.approx(expected)


def test_no_evidence_leaves_the_forecast_alone():
    draws = sample(PORTFOLIO.initiative("voice-notes"), 1, 200)
    assert weigh(draws, []) == [1 / 200] * 200


def test_evidence_moves_weight_towards_futures_that_fit():
    draws = [Draw(10, 0.1, 3), Draw(10, 0.8, 3)]
    low, high = weigh(draws, [measured("voice-notes", 9, 0.12)])
    assert low > 0.99 and low + high == pytest.approx(1)


@given(st.lists(st.floats(-1e4, 1e4), min_size=1, max_size=50))
def test_percentiles_are_ordered_and_come_from_the_draws(values: list[float]):
    f = summarise(values, [1 / len(values)] * len(values))
    assert f.p10 <= f.p50 <= f.p90
    assert {f.p10, f.p50, f.p90} <= set(values)


def test_share_above_agrees_with_sampling():
    r = Range(low=50, likely=200, high=700)
    assert share_above(r, 50) == 1 and share_above(r, 700) == 0
    assert share_above(r, 200) == pytest.approx(500 / 650)
    assert share_above(r, 199.9999) == pytest.approx(500 / 650, abs=1e-4)


def test_committee_requires_the_cheapest_sufficient_control():
    verdict = committee(PORTFOLIO, "depot-search")
    assert verdict.decision == "conditions"
    assert [c.name for c in verdict.required] == ["filter in the database"]
    risk = next(r for r in PORTFOLIO.risks if r.initiative == "depot-search")
    assert not acceptable(exposure(risk, [], PORTFOLIO.appetite), PORTFOLIO.appetite)
    assert acceptable(exposure(risk, verdict.required, PORTFOLIO.appetite), PORTFOLIO.appetite)


def test_best_forecast_is_refused_when_no_control_is_enough():
    judged = judge(PORTFOLIO)
    best = max(judged, key=lambda n: judged[n][0].p50)
    assert best == "auto-credit"
    assert judged[best][1].decision == "refused"
    assert "refused" in PLAN.left_out[best]


def test_shared_foundation_is_built_despite_its_own_weak_forecast():
    assert judge(PORTFOLIO)["gateway"][0].chance < PORTFOLIO.start_floor
    assert PLAN.slots["gateway"].start == 1


@settings(max_examples=15, deadline=None)
@given(st.integers(2, 12))
def test_plans_respect_capacity_and_order(capacity: int):
    portfolio = PORTFOLIO.model_copy(update={"capacity": capacity})
    plan = make_plan(portfolio)
    for month in range(1, 13):
        assert load_in(portfolio, plan.slots, month) <= capacity
    for name, slot in plan.slots.items():
        for need in portfolio.initiative(name).needs:
            assert plan.slots[need].launch <= slot.start
    assert set(plan.slots) | set(plan.left_out) == {i.id for i in portfolio.initiatives}


def test_evidence_stops_one_initiative_and_changes_the_plan():
    decisions = decide(PORTFOLIO, PLAN, EVIDENCE, NOW)
    assert {d.initiative: d.action for d in decisions} == {
        "gateway": "continue",
        "voice-notes": "stop",
    }
    changed = replan(PORTFOLIO, PLAN, decisions, NOW)
    assert changed.slots["voice-notes"].stopped == NOW
    assert "voice-dispatch" in PLAN.slots and "voice-dispatch" in changed.left_out
    assert "quote-drafts" in PLAN.left_out and "quote-drafts" in changed.slots


def test_history_is_never_rewritten():
    changed = replan(PORTFOLIO, PLAN, decide(PORTFOLIO, PLAN, EVIDENCE, NOW), NOW)
    for name, slot in PLAN.slots.items():
        if slot.start < NOW:
            after = changed.slots[name]
            assert (after.start, after.launch) == (slot.start, slot.launch)


def test_surprising_evidence_asks_for_a_person():
    [decision] = decide(PORTFOLIO, PLAN, [measured("voice-notes", 1, 0.95)], NOW)
    assert decision.action == "look closer"
    assert decision.after.effective < 20


def test_foundation_in_use_is_never_stopped_automatically():
    facts = [measured("gateway", 2, 0.02), measured("gateway", 6, 0.05)]
    strict = PORTFOLIO.model_copy(update={"stop_floor": 1.0})
    assert decide(strict, PLAN, facts, NOW)[0].action == "look closer"


def test_evidence_must_be_possible():
    with pytest.raises(ValueError, match="not live"):
        decide(PORTFOLIO, PLAN, [measured("quote-drafts", 1, 0.5)], NOW)
    with pytest.raises(ValueError, match="after month"):
        decide(PORTFOLIO, PLAN, [measured("voice-notes", 7, 0.5)], NOW)


def test_documents_name_owners_reasons_and_gaps():
    decisions = decide(PORTFOLIO, PLAN, EVIDENCE, NOW)
    changed = replan(PORTFOLIO, PLAN, decisions, NOW)
    text = rfc(PORTFOLIO, changed, decisions)
    assert "voice-notes: stop." in text and "filter in the database (Knowledge team)" in text
    assert "stopped month 9" in roadmap(PORTFOLIO, changed)
    [gap] = runbook_gaps(PORTFOLIO, changed)
    assert gap == "claims-triage goes live in month 9 without a runbook"
    assert "Voice notes" not in runbooks(PORTFOLIO, changed)


def test_unknown_dependency_and_bad_file_are_refused(tmp_path, capsys):
    data = json.loads((FIXTURES / "portfolio.json").read_text())
    data["initiatives"][0]["needs"] = ["magic"]
    with pytest.raises(ValueError, match="magic"):
        Portfolio.model_validate(data)
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data))
    assert main(["demo", "--portfolio", str(path)]) == 2
    assert "Cannot plan this" in capsys.readouterr().err


def test_stopped_work_frees_its_people():
    slots = {"voice-notes": Slot(3, 5, stopped=9)}
    assert [load_in(PORTFOLIO, slots, m) for m in (2, 3, 5, 8, 9)] == [0, 2, 1, 1, 0]
