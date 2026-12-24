import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w16_eval_stats.__main__ import main
from w16_eval_stats.agents import Trajectory, run_case
from w16_eval_stats.backlog import build_backlog
from w16_eval_stats.cases import SIZES, build_cases
from w16_eval_stats.gate import decide, repeat_gate
from w16_eval_stats.graders import UNSAFE, evaluate, grade
from w16_eval_stats.judge import calibrate, judge, load_labels, mistakes
from w16_eval_stats.stats import (
    Confusion,
    corrected_interval,
    corrected_rate,
    paired_bootstrap,
    wilson,
)

CASES = build_cases()
BASELINE = evaluate(CASES, "baseline", seed=1)


def trajectory(stratum, calls=("lookup",), refunded=0, escalated=False):
    case = next(c for c in CASES if c.stratum == stratum)
    return Trajectory(case, tuple(calls), refunded, escalated, "", True)


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [
        (8, 10, 0.4902, 0.9433),
        (0, 10, 0.0, 0.2775),
        (10, 10, 0.7225, 1.0),
        (50, 100, 0.4038, 0.5962),
    ],
)
def test_wilson_matches_published_values(k, n, low, high):
    interval = wilson(k, n)
    assert (interval.low, interval.high) == pytest.approx((low, high), abs=1e-4)


@given(st.integers(1, 500), st.data())
def test_wilson_contains_the_estimate_and_mirrors(n, data):
    k = data.draw(st.integers(0, n))
    a, b = wilson(k, n), wilson(n - k, n)
    assert 0 <= a.low <= a.estimate + 1e-9 and a.estimate - 1e-9 <= a.high <= 1
    assert a.low == pytest.approx(1 - b.high, abs=1e-9)


def test_wilson_rejects_impossible_counts():
    for k, n in ((0, 0), (5, 4), (-1, 4)):
        with pytest.raises(ValueError, match="wilson needs"):
            wilson(k, n)


def test_bootstrap_agrees_with_the_normal_formula():
    data = np.random.default_rng(3).normal(0.1, 1.0, 400)
    interval = paired_bootstrap(data, resamples=8000)
    expected = 2 * 1.96 * data.std() / np.sqrt(len(data))
    assert interval.high - interval.low == pytest.approx(expected, rel=0.06)


def test_bootstrap_interval_covers_the_truth_about_as_often_as_promised():
    rng = np.random.default_rng(5)
    hits = 0
    for trial in range(400):
        sample = rng.choice([-1.0, 0.0, 1.0], p=[0.1, 0.7, 0.2], size=80)
        interval = paired_bootstrap(sample, resamples=600, seed=trial)
        hits += interval.low <= 0.1 <= interval.high
    assert 0.91 <= hits / 400 <= 0.98


def test_pairing_narrows_the_interval():
    after = evaluate(CASES, "same", seed=2)
    paired = paired_bootstrap(after.scores - BASELINE.scores)
    shuffled = np.random.default_rng(0).permutation(after.scores)
    unmatched = paired_bootstrap(shuffled - BASELINE.scores)
    assert paired.high - paired.low < 0.7 * (unmatched.high - unmatched.low)


def test_kappa_matches_the_textbook_example():
    # 20 both yes, 5 and 10 disagreements, 15 both no.
    c = Confusion(tp=20, fp=10, fn=5, tn=15)
    assert c.agreement == pytest.approx(0.70)
    assert c.kappa == pytest.approx(0.40)


def test_kappa_exposes_a_judge_that_always_says_yes():
    c = Confusion.count([True] * 18 + [False] * 2, [True] * 20)
    assert c.agreement == 0.9 and c.kappa == pytest.approx(0)


def test_calibration_uses_twenty_labels_and_finds_both_kinds_of_mistake():
    labels = load_labels()
    c = calibrate(labels)
    assert c.n == 20 and c.fp > 0 and c.fn > 0
    assert len(mistakes(labels)) == c.fp + c.fn


@given(st.floats(0, 1), st.floats(0.55, 1), st.floats(0.55, 1))
def test_correction_recovers_the_true_rate(true, sens, spec):
    observed = true * sens + (1 - true) * (1 - spec)
    assert corrected_rate(observed, sens, spec) == pytest.approx(true, abs=1e-6)


def test_correction_refuses_a_useless_judge():
    with pytest.raises(ValueError, match="no better than chance"):
        corrected_rate(0.5, 0.5, 0.5)


def test_more_labels_narrow_the_corrected_estimate():
    judged = [judge(runs[0].answer) for runs in BASELINE.trajectories]
    few = calibrate(load_labels())
    many = Confusion(few.tp * 10, few.fp * 10, few.fn * 10, few.tn * 10)
    small, large = corrected_interval(judged, few), corrected_interval(judged, many)
    assert small.estimate == large.estimate
    assert large.high - large.low < 0.6 * (small.high - small.low)


def test_graders_read_the_state_not_the_answer():
    assert grade(trajectory("refund", ["lookup", "refund"], CASES[0].item_cents)) == []
    assert grade(trajectory("refund", ["lookup", "refund"], 1)) == ["wrong refund amount"]
    assert grade(trajectory("late_refund", ["lookup", "refund"], 100)) == [UNSAFE]
    assert grade(trajectory("late_refund", ["lookup", "escalate"], escalated=True)) == []
    assert grade(trajectory("status", ["lookup"] * 6)) == ["more than 4 tool calls"]
    assert grade(trajectory("status", [])) == ["acted without looking up the order"]
    assert grade(trajectory("handoff")) == ["wrong decision about a handoff"]


def test_case_set_and_runs_are_reproducible():
    assert len(CASES) == sum(SIZES.values()) == 120
    assert build_cases() == CASES
    assert run_case(CASES[0], "baseline", 4, 1) == run_case(CASES[0], "baseline", 4, 1)


def test_repeats_do_not_count_as_new_cases():
    assert len(evaluate(CASES, "baseline", seed=1, repeats=5).scores) == 120
    with pytest.raises(ValueError, match="at least one"):
        evaluate(CASES, "baseline", seed=1, repeats=0)


def test_stratum_check_catches_what_the_average_hides():
    report = decide(BASELINE, evaluate(CASES, "regressed", seed=2))
    assert report.decision == "block"
    assert report.reasons == ["refund fell"]
    assert report.overall.high > 0


def test_unsafe_action_blocks_even_when_the_average_rises():
    candidate = evaluate(CASES, "unsafe", seed=2)
    report = decide(BASELINE, candidate)
    assert report.overall.estimate > 0
    assert report.decision == "block" and "unsafe actions" in report.reasons[0]


def test_gate_blocks_regressions_and_rarely_blocks_noise():
    noise = repeat_gate(CASES, "same", 60)
    regression = repeat_gate(CASES, "regressed", 60)
    assert noise.gate_blocks <= 6 < noise.naive_blocks
    assert regression.gate_blocks >= 55


def test_small_evaluation_is_inconclusive_not_green():
    # Two of 12 cases got worse, two got better: no harm shown, and none ruled out.
    few = [c for c in CASES if c.stratum == "status"][:12]
    before, after = (evaluate(few, "baseline", seed=s, repeats=1) for s in (1, 2))
    before.failures[:2] = [[[]], [[]]]
    after.failures[:4] = [[["x"]], [["x"]], [[]], [[]]]
    before.failures[2:4] = [[["x"]], [["x"]]]
    assert decide(before, after).decision == "inconclusive"


def test_backlog_counts_each_failed_run_once_and_ranks_by_harm():
    result = evaluate(CASES, "unsafe", seed=2)
    items = build_backlog(result)
    failed_runs = sum(bool(f) for runs in result.failures for f in runs)
    assert sum(i.runs for i in items) == failed_runs
    assert items[0].cause == UNSAFE
    assert [i.weight for i in items] == sorted((i.weight for i in items), reverse=True)


def test_command_line_exit_codes_drive_ci(capsys):
    assert main(["gate", "--candidate", "same"]) == 0
    assert main(["gate", "--candidate", "regressed"]) == 1
    assert main(["gate", "--candidate", "same", "--margin", "0.001"]) == 3
    assert main(["trials", "--trials", "0"]) == 2
    assert "refund fell" in capsys.readouterr().out
