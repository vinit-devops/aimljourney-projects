import types
import warnings

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w38_migration import compat, router_v1, router_v2
from w38_migration.__main__ import main
from w38_migration.documents import Evidence, adrs, load_case, rfc, roi
from w38_migration.learning import learn_words, review_ideas
from w38_migration.rollout import MARGIN, MAX_CRASHES, SAFETY_MARGIN, canary, in_canary, shadow
from w38_migration.router_v2 import Policy
from w38_migration.semver import Version, check_release, compare, required_bump
from w38_migration.sequential import Difference, false_alarms
from w38_migration.traffic import VARIANTS, WORDS, Ticket, control, tickets

TRAFFIC = tickets(12_000, 1)
CASE = load_case()


def module(source: str) -> types.ModuleType:
    made = types.ModuleType("example")
    exec(source, made.__dict__)
    return made


@pytest.mark.parametrize(
    ("old", "new", "bump"),
    [
        ("def f(a): ...", "def f(a): return 1", "patch"),
        ("def f(a): ...", "def f(a, b=1): ...", "minor"),
        ("def f(a): ...", "def f(a): ...\ndef g(): ...", "minor"),
        ("def f(a): ...", "def f(a, b): ...", "major"),
        ("def f(a, b=1): ...", "def f(a, b): ...", "major"),
        ("def f(a, b): ...", "def f(b, a): ...", "major"),
        ("def f(a): ...", "def f(*, a): ...", "major"),
        ("def f(a: int): ...", "def f(a: str): ...", "major"),
        ("def f() -> int: ...", "def f() -> str: ...", "major"),
        ("def f(): ...", "", "major"),
        ("def _f(): ...", "", "patch"),
    ],
)
def test_checker_finds_the_required_bump(old, new, bump):
    assert required_bump(compare(module(old), module(new))) == bump


def test_dishonest_version_number_is_caught():
    assert check_release(router_v1, router_v2, "1.4.0", "2.0.0")
    assert not check_release(router_v1, router_v2, "1.4.0", "1.5.0")
    with pytest.raises(ValueError, match="higher version"):
        check_release(router_v1, router_v2, "2.0.0", "2.0.0")


def test_versions_sort_by_number_and_reject_odd_input():
    assert Version.parse("1.10.0") > Version.parse("1.9.9")
    for text in ("1.2", "1.02.0", "1.2.x", "v1.2.0", "1.2.²"):
        with pytest.raises(ValueError, match=r"version|zero"):
            Version.parse(text)


def test_shim_keeps_the_interface_and_warns():
    assert compare(router_v1, compat) == []
    compat.calls.clear()
    with pytest.warns(DeprecationWarning, match=r"goes away in 3\.0\.0"):
        assert compat.route("refund please") == "billing"
    with pytest.warns(DeprecationWarning):
        assert compat.queues() == router_v1.queues()
    assert compat.calls == {"route(text)": 1, "queues()": 1}


@given(
    st.sampled_from(list(WORDS)).flatmap(
        lambda q: st.lists(st.sampled_from([*WORDS[q], "hello"]), max_size=5)
    )
)
def test_shim_agrees_with_v1_when_only_one_queue_is_mentioned(words):
    text = " ".join(words)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        assert compat.route(text) == router_v1.route(text)


def test_known_behaviour_change_is_written_down():
    """Same signature, different answer. The interface checker can't see this one."""
    text = "refund late courier"
    assert router_v1.route(text) == "billing"
    assert router_v2.route(text).queue == "delivery"
    with pytest.raises(ValueError, match="needs some text"):
        router_v2.route(" ")


def test_shadow_serves_the_old_answer_and_survives_crashes():
    def broken(text: str) -> str:
        raise RuntimeError("boom")

    result = shadow(control, broken, TRAFFIC[:100])
    assert result.crashes == 100
    assert not result.passed
    assert shadow(control, VARIANTS["good"], TRAFFIC[:500]).passed


def test_harmful_version_is_rolled_back_for_its_safety_tickets():
    run = canary(control, VARIANTS["harmful"], TRAFFIC)
    assert run.decision == "rollback"
    assert "safety" in run.reason
    assert run.all_tickets.mean < 0  # The average alone looks like an improvement.


def test_good_version_is_promoted_only_in_the_last_stage():
    run = canary(control, VARIANTS["good"], tickets(12_000, 34))
    assert run.decision == "promote"
    assert [share for share, _ in run.stages] == [0.05, 0.25, 0.5]
    assert run.all_tickets.interval()[1] < MARGIN
    assert run.safety.interval()[1] < SAFETY_MARGIN


def test_too_little_traffic_gives_no_verdict():
    assert canary(control, VARIANTS["good"], TRAFFIC[:3000]).decision == "hold"


def test_crashing_version_is_stopped_early():
    def broken(text: str) -> str:
        raise RuntimeError("boom")

    run = canary(control, broken, TRAFFIC)
    assert run.decision == "rollback"
    assert run.crashes == MAX_CRASHES + 1
    assert run.seen < 1000


def test_identical_versions_are_not_rolled_back():
    decisions = {canary(control, control, tickets(8000, seed)).decision for seed in range(8)}
    assert "rollback" not in decisions


@given(st.integers(0, 10**6), st.floats(0, 1), st.floats(0, 1))
def test_sender_stays_in_the_canary_when_it_grows(ticket, a, b):
    small, large = sorted((a, b))
    assert not in_canary(ticket, small) or in_canary(ticket, large)


def test_peeking_inflates_ordinary_intervals_only():
    once, often = (false_alarms(looks, 200, 400, 0.25, seed=3) for looks in (1, 40))
    assert once.fixed < 0.1
    assert often.fixed > 0.2
    assert often.sequential <= 0.05


def test_difference_estimate_is_right_when_the_share_changes():
    estimate = Difference(expected=0.3)
    for ticket in tickets(20_000, 9):
        share = 0.1 if ticket.id < 10_000 else 0.5
        chosen = in_canary(ticket.id, share)
        # The new version is wrong on every fifth ticket, the old one on every second.
        estimate.add(chosen, ticket.id % (5 if chosen else 2) == 0, share)
    low, high = estimate.interval()
    assert low < -0.3 < high
    assert high - low < 0.1


def test_policy_that_only_memorizes_is_refused():
    memorized, threshold, learned = review_ideas(tickets(3000, 5), 1.5, 0.6)
    assert memorized.seen_saving > learned.seen_saving
    assert abs(memorized.saving) < 0.02
    assert not memorized.accepted
    assert learned.accepted
    assert learned.saving > threshold.saving


def test_learned_words_need_enough_clear_evidence():
    rows = [Ticket(i, "fumes hello", "safety") for i in range(30)]
    rows += [Ticket(i, "hello doorstep", "delivery") for i in range(10)]
    assert learn_words(rows, minimum=20) == {"fumes": "safety"}
    policy = Policy(extra_words={"smoke": "billing"})
    assert router_v2.route("smoke", policy=policy).queue == "safety"


def test_roi_reports_a_migration_that_never_pays_back():
    good, bad = roi(CASE, 0.1), roi(CASE, 0.0)
    assert good.monthly == pytest.approx(40_000 * 0.1 * 1.5 - 700)
    assert good.payback_months == pytest.approx(27_000 / 5300)
    assert bad.payback_months is None
    assert bad.net < -27_000
    with pytest.raises(ValidationError):
        type(CASE).model_validate({**CASE.model_dump(), "tickets": 1})


def test_documents_carry_the_evidence_and_owners():
    evidence = Evidence(
        compare(router_v1, router_v2),
        canary(control, VARIANTS["good"], tickets(12_000, 34)),
        canary(control, VARIANTS["harmful"], TRAFFIC),
        review_ideas(tickets(3000, 5), 1.5, 0.6),
        CASE,
    )
    text, records = rfc(evidence), adrs(evidence)
    assert "queues() was removed" in text
    assert f"{evidence.good.all_tickets.mean:+.1%}" in text
    assert "## Going back" in text
    assert len(records) == 3
    assert all("Owner:" in r and "## Rejected" in r and "## Reopen when" in r for r in records)
    assert "Refused: memorize past tickets" in records[2]


def test_command_line_rejects_impossible_values(capsys):
    assert main(["peek", "--looks", "0"]) == 2
    assert main(["canary", "--tickets", "0"]) == 2
    assert "at least 1 ticket" in capsys.readouterr().err
