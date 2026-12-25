import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w25_case_reviews.__main__ import main
from w25_case_reviews.contracts import FIXTURES, Answer, Failure, System, load_answer, load_cases
from w25_case_reviews.estimate import estimate, failures, tipping_point, viable
from w25_case_reviews.governance import APPROVERS, CONTROLS, Approval, approval_problems, tier
from w25_case_reviews.migrate import CannotPlan, plan_problems, plan_waves
from w25_case_reviews.review import buzzword_score, review, share
from w25_case_reviews.tco import Offer, Range, break_even, compare, likely_total, load_offers

CASES = load_cases()
SUPPORT = CASES["support-assistant"]
GOOD = load_answer(FIXTURES / "answer-good.json")
WEAK = load_answer(FIXTURES / "answer-weak.json")


def finding(answer: Answer, check: str):
    return next(f for f in review(SUPPORT, answer) if f.check == check)


def changed(**fields: object) -> Answer:
    return Answer.model_validate(GOOD.model_dump() | fields)


def test_every_case_has_a_right_and_a_wrong_option():
    assert len(CASES) == 5
    for case in CASES.values():
        assert 1 <= len(viable(case)) < len(case.options)


def test_estimate_matches_hand_arithmetic():
    option = SUPPORT.option("managed-rag")
    assert option
    numbers = estimate(SUPPORT.load, option)
    assert numbers.peak_qps == pytest.approx(40_000 / 86_400 * 4)
    assert numbers.monthly_cost == pytest.approx(900 + 1.2 * (3000 * 0.5 + 300 * 1.5))
    assert numbers.index_gb == pytest.approx(6 * 768 * 4 * 1.5 / 1000)


def test_tipping_point_is_the_edge():
    option = viable(SUPPORT)[0]
    limit = tipping_point(SUPPORT, option, "daily_requests")
    assert limit is not None
    for factor, broken in ((0.999, False), (1.001, True)):
        load = SUPPORT.load.model_copy(update={"daily_requests": limit * factor})
        assert bool(failures(SUPPORT, option, load)) is broken


def test_break_even_is_where_likely_totals_meet():
    offers = load_offers()
    volume = break_even(offers["buy"], offers["build"], 36)
    assert volume is not None
    assert likely_total(offers["buy"], volume, 36) == pytest.approx(
        likely_total(offers["build"], volume, 36)
    )
    assert break_even(offers["build"], offers["buy"], 36) is None


def test_uncertainty_can_disagree_with_the_likely_values():
    offers = load_offers()
    volume = break_even(offers["buy"], offers["build"], 36)
    assert volume is not None
    result = compare(offers["buy"], offers["build"], volume, 36)
    assert result.build_wins < 0.4  # overruns are larger than underruns, so a tie is not even odds
    assert result.build_p90 - result.build_p10 > result.buy_p90 - result.buy_p10


def test_fixed_ranges_give_one_answer():
    flat = Range(low=5, likely=5, high=5)
    offer = Offer(upfront=flat, monthly=flat, per_case=flat)
    result = compare(offer, offer, 10, 12, draws=50)
    assert result.buy_p10 == result.buy_p90 == 5 + 12 * (5 + 50)
    with pytest.raises(ValueError):
        Range(low=3, likely=2, high=5)


@given(st.data())
def test_every_plan_passes_its_own_checker(data: st.DataObject):
    systems = [System(id="s0", users=1, risk=1)]
    for n in range(1, data.draw(st.integers(1, 7))):
        needs = data.draw(st.sets(st.sampled_from([s.id for s in systems])))
        risk, back = data.draw(st.integers(1, 3)), data.draw(st.booleans())
        systems.append(System(id=f"s{n}", users=50, risk=risk, reversible=back, needs=list(needs)))
    if len(systems) > 1:
        capacity = data.draw(st.integers(1, 3))
        assert plan_problems(systems, capacity, plan_waves(systems, capacity)) == []


def test_circular_or_pilotless_migrations_are_refused():
    pilot = System(id="pilot", users=1, risk=1)
    loop = [
        System(id="a", users=50, risk=2, needs=["b"]),
        System(id="b", users=50, risk=2, needs=["a"]),
    ]
    with pytest.raises(CannotPlan, match="circular"):
        plan_waves([pilot, *loop], 2)
    with pytest.raises(CannotPlan, match="pilot"):
        plan_waves([System(id="big", users=100, risk=3)], 2)


def test_approval_dies_when_facts_change_or_time_passes():
    facts = frozenset({"public_output", "personal_data"})
    approval = Approval(facts, APPROVERS[2], frozenset(CONTROLS[2]), decided_day=0)
    assert approval_problems(approval, set(facts), 180) == []
    assert "expires" in approval_problems(approval, set(facts), 181)[0]
    assert len(approval_problems(approval, set(facts) | {"acts_alone", "hard_to_undo"}, 1)) == 3
    assert tier(["affects_people"]) == 3
    with pytest.raises(ValueError):
        tier(["scary"])


def test_review_beats_buzzword_counting():
    assert buzzword_score(WEAK) > buzzword_score(GOOD)
    assert share(review(SUPPORT, WEAK)) < 0.25 < 0.75 <= share(review(SUPPORT, GOOD)) < 1


def test_adding_buzzwords_never_changes_the_score():
    stuffed = changed(summary=WEAK.summary * 3)
    assert buzzword_score(stuffed) > buzzword_score(GOOD)
    assert review(SUPPORT, stuffed) == review(SUPPORT, GOOD)


def test_average_given_as_peak_is_named():
    numbers = GOOD.estimates.model_dump() | {"peak_qps": 0.46}
    assert "average, not the peak" in finding(changed(estimates=numbers), "Estimates").feedback


def test_rejection_must_cite_a_requirement_that_really_fails():
    wrong = [
        {"option": "managed-agent", "fails": "R3", "because": "worse answers"},
        GOOD.rejected[1],
    ]
    result = finding(changed(rejected=[wrong[0], GOOD.rejected[1].model_dump()]), "Alternatives")
    assert result.score == 1
    assert "does not fail R3; it fails R1, R2, R4" in result.feedback


def test_fallback_that_needs_the_failed_part_is_caught():
    plan = Failure(
        component="search-index",
        signal="empty results",
        threshold=0.1,
        fallback="search again",
        fallback_uses=["search-index"],
    )
    result = finding(changed(failures=[plan.model_dump()]), "Failure plans")
    assert result.score == 0
    assert "needs search-index to be working" in result.feedback


@pytest.mark.parametrize(
    ("value", "score"), [(39_000, 0), (45_000, 1), (70_000, 2), (87_000, 2), (90_000, 0)]
)
def test_trigger_must_fire_while_there_is_time(value: float, score: int):
    trigger = {"field": "daily_requests", "value": value}
    assert finding(changed(reopen_when=trigger), "Reopen trigger").score == score


def test_cli_exit_codes(tmp_path, capsys):
    assert main(["review", str(FIXTURES / "answer-good.json")]) == 0
    assert main(["review", str(FIXTURES / "answer-weak.json")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(GOOD.model_dump() | {"chosen": "magic"}))
    assert main(["review", str(bad)]) == 2
    assert "unknown option 'magic'" in capsys.readouterr().err


def test_template_is_a_valid_answer_that_fails(tmp_path, capsys):
    main(["template", "refund-agent"])
    blank = tmp_path / "mine.json"
    blank.write_text(capsys.readouterr().out)
    assert main(["review", str(blank)]) == 1
