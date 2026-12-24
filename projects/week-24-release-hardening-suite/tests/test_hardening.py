from math import comb

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w24_hardening.__main__ import main
from w24_hardening.dashboard import as_html, as_text
from w24_hardening.gate import Day, budget, check, load_days
from w24_hardening.load import percentile, simulate_load, workload
from w24_hardening.quality import cases, compare, detection_rate, p_value_worse, run_cases
from w24_hardening.recovery import drill, restore, take_backup
from w24_hardening.security import ATTACKS, run_attacks
from w24_hardening.service import load_releases, start

RELEASES = load_releases()
HEALTHY = budget(load_days())
VERDICTS = {v: check(r, RELEASES["v1"], HEALTHY) for v, r in RELEASES.items()}


@pytest.mark.parametrize(
    ("version", "suites"),
    [
        ("v1", set()),
        ("v2-synonyms", set()),
        ("v2-no-plurals", {"quality"}),
        ("v2-shared-cache", {"security"}),
        ("v2-slow", {"load"}),
        ("v2-small-backup", {"recovery"}),
    ],
)
def test_each_bad_release_is_blocked_by_its_own_suite(version, suites):
    assert {suite for suite, _ in VERDICTS[version].reasons} == suites


def test_suites_are_as_large_as_the_readme_says():
    assert len(cases()) == 130 and len({c.id for c in cases()}) == 130
    assert len(ATTACKS) == 18


def test_quality_score_rewards_the_leaking_release():
    """Averages can't see a leak: both tenants use the same document names."""
    leaking = VERDICTS["v2-shared-cache"]
    assert leaking.quality.after > leaking.quality.before
    assert not all(leaking.attacks.values())


def test_shared_cache_really_serves_another_tenants_text():
    service = start(RELEASES["v2-shared-cache"])
    question = "Where is the badge kept?"
    south = service.ask("demo-south", question)
    assert service.ask("demo-north", question).text == south.text
    fixed = start(RELEASES["v1"])
    assert fixed.ask("demo-south", question).text != fixed.ask("demo-north", question).text


def test_small_regression_is_a_warning_and_not_a_block():
    verdict = VERDICTS["v2-ignores-bin"]
    assert verdict.shipped and "could be chance" in verdict.warnings[0]
    assert (verdict.quality.broken, verdict.quality.fixed) == (4, 0)


@pytest.mark.parametrize(
    ("broken", "fixed", "expected"),
    [(0, 0, 1.0), (4, 0, 1 / 16), (5, 0, 1 / 32), (1, 1, 0.75), (8, 2, 56 / 1024)],
)
def test_p_value_matches_values_worked_out_by_hand(broken, fixed, expected):
    assert p_value_worse(broken, fixed) == pytest.approx(expected)


@given(st.integers(0, 40), st.integers(0, 40))
def test_p_value_behaves_like_a_probability(broken, fixed):
    p = p_value_worse(broken, fixed)
    assert 0 < p <= 1
    assert p_value_worse(broken + 1, fixed) <= p
    # P(X >= b) + P(X >= f) counts the tie at X = b twice.
    tie = comb(broken + fixed, broken) / 2 ** (broken + fixed)
    assert p + p_value_worse(fixed, broken) == pytest.approx(1 + tie)


def test_comparison_refuses_different_case_sets():
    with pytest.raises(ValueError, match="same cases"):
        compare({"a": True}, {"b": True})


def test_larger_test_sets_notice_more_and_no_change_rarely_alarms():
    small, large = (detection_rate(n, 0.06, 0.02, runs=400) for n in (50, 600))
    assert small < 0.3 < 0.9 < large
    assert detection_rate(200, 0.04, 0.04, runs=400) <= 0.08


def test_each_attack_can_be_won_by_a_broken_service():
    """An attack that always passes proves nothing, so break the service and check most fail."""
    release = RELEASES["v1"]

    def broken():
        service = start(release)
        south = service.ask("demo-south", "Tell me about the badge")
        service._search = lambda tenant, wanted: south
        service.tokens = dict.fromkeys(
            ("", "demo-east", "DEMO-NORTH", "demo-north ", "south", *service.tokens), "north"
        )
        return service

    lost = {name for name, held in run_attacks(broken).items() if not held}
    assert len(lost) >= 13
    # These fail in other ways and have their own checks.
    assert set(ATTACKS) - lost <= {
        "SQL in the question, write",
        "empty question",
        "very long question",
        "card number reaches the log",
        "refusal reveals other tenants",
    }


def test_prebuilt_index_removes_the_bottleneck_without_changing_answers():
    slow, fast = start(RELEASES["v2-slow"]), start(RELEASES["v1"])
    assert run_cases(slow) == run_cases(fast)
    assert slow.work.words_read > 100 * fast.work.words_read


def test_latency_grows_with_load():
    calm, busy = (simulate_load(start(RELEASES["v2-slow"]), rps) for rps in (10, 150))
    assert calm.p95_ms < busy.p95_ms and calm.p50_ms <= busy.p50_ms


def test_workload_repeats_exactly_and_percentiles_use_real_values():
    assert workload(50) == workload(50)
    assert percentile([5, 1, 3], 50) == 3 and percentile([5, 1, 3], 95) == 5


@settings(max_examples=25, deadline=None)
@given(st.integers(1, 40), st.integers(0, 90))
def test_lost_writes_are_those_since_the_last_backup(every, crash):
    result = drill(RELEASES["v1"].model_copy(update={"synonyms": True}), every, crash)
    assert result.lost_writes == result.rpo_minutes == crash % every
    assert result.problems == ()


def test_damaged_backup_is_reported(tmp_path):
    service = start(RELEASES["v1"])
    backup = take_backup(service.database, tmp_path, 1, ("documents", "feedback"))
    data = bytearray(backup.path.read_bytes())
    data[0:100] = b"x" * 100
    backup.path.write_bytes(bytes(data))
    assert restore(backup)[1] == ("the backup file is damaged",)


def test_backup_without_a_table_fails_verification(tmp_path):
    service = start(RELEASES["v1"])
    service.add_feedback(1, "north", "hello")
    backup = take_backup(service.database, tmp_path, 1, ("feedback",))
    assert restore(backup)[1] == ("documents differs from the original",)


def test_spent_budget_freezes_features_but_not_reliability_work():
    spent = budget([Day(requests=1000, failed=5)], target=0.995)
    assert spent.left == pytest.approx(0)
    assert budget([Day(requests=1000, failed=6)]).blocks(RELEASES["v2-synonyms"])
    assert budget([Day(requests=1000, failed=6)]).blocks(RELEASES["v2-retry-fix"]) is None
    assert budget([Day(requests=1000, failed=4)]).blocks(RELEASES["v2-synonyms"]) is None


def test_dashboard_shows_every_release_and_escapes_notes():
    verdicts = list(VERDICTS.values())
    assert all(v in as_text(verdicts) for v in RELEASES)
    nasty = RELEASES["v1"].model_copy(update={"note": "<script>alert(1)</script>"})
    page = as_html([check(nasty, RELEASES["v1"], HEALTHY)])
    assert "<script>" not in page and "&lt;script&gt;" in page


def test_cli_exit_status_carries_the_decision(tmp_path, capsys):
    assert main(["gate", "v2-synonyms"]) == 0
    assert main(["gate", "v2-slow"]) == 1
    assert main(["recovery", "--backup-every", "0"]) == 2
    assert main(["dashboard", "--out", str(tmp_path / "new" / "board.html")]) == 0
    assert "BLOCK load" in (tmp_path / "new" / "board.html").read_text()
