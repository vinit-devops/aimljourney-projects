import shutil

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w25_coding_kata import oracles
from w25_coding_kata.__main__ import main
from w25_coding_kata.runner import (
    PROBLEMS,
    SOLUTIONS,
    STARTER,
    WRONG,
    judge,
    judge_safely,
    minutes_used,
    start,
)
from w25_coding_kata.solutions.edit_script import edit_script
from w25_coding_kata.solutions.longest_window import longest_window
from w25_coding_kata.solutions.pack_context import pack_context
from w25_coding_kata.solutions.rate_limiter import RateLimiter
from w25_coding_kata.solutions.schedule import schedule
from w25_coding_kata.solutions.ttl_cache import TTLCache

WRONG_FILES = sorted(WRONG.glob("*.py"))


@pytest.mark.parametrize("name", PROBLEMS)
def test_reference_answers_pass(name: str):
    outcome = judge(PROBLEMS[name], SOLUTIONS / f"{name}.py")
    assert outcome.status == "passed", outcome
    assert outcome.cases >= 300


@pytest.mark.parametrize("name", PROBLEMS)
def test_starters_are_not_started_rather_than_wrong(name: str):
    assert judge(PROBLEMS[name], STARTER / f"{name}.py").status == "not started"


@pytest.mark.parametrize("path", WRONG_FILES, ids=lambda p: p.stem)
def test_wrong_answers_are_caught_with_an_input(path):
    outcome = judge(PROBLEMS[path.stem.partition("__")[0]], path)
    assert outcome.status == "failed"
    assert outcome.given and outcome.detail


def test_every_problem_has_a_wrong_answer():
    assert {p.stem.partition("__")[0] for p in WRONG_FILES} == set(PROBLEMS)


def test_unlocked_code_passes_alone_and_fails_only_in_threads():
    for name in ("ttl_cache", "rate_limiter"):
        unlocked = judge(PROBLEMS[name], WRONG / f"{name}__no_lock.py")
        reference = judge(PROBLEMS[name], SOLUTIONS / f"{name}.py")
        assert unlocked.cases == reference.cases  # it reached the last input, the threaded one
        assert "threads overlapped" in unlocked.detail


def test_endless_loop_is_stopped(tmp_path):
    answer = tmp_path / "schedule.py"
    answer.write_text("def schedule(jobs):\n    while True:\n        pass\n")
    assert judge_safely(PROBLEMS["schedule"], answer, seconds=1.5).status == "timed out"


def test_crash_reports_the_input(tmp_path):
    answer = tmp_path / "longest_window.py"
    answer.write_text("def longest_window(tokens, limit):\n    return (0, tokens[0] and 0)\n")
    outcome = judge_safely(PROBLEMS["longest_window"], answer)
    assert outcome.status == "crashed"
    assert "IndexError" in outcome.detail
    assert outcome.given.startswith("tokens=[]")


def test_syntax_error_and_missing_name_are_results(tmp_path):
    broken = tmp_path / "schedule.py"
    broken.write_text("def schedule(:\n")
    assert "SyntaxError" in judge(PROBLEMS["schedule"], broken).detail
    broken.write_text("x = 1\n")
    assert "AttributeError" in judge(PROBLEMS["schedule"], broken).detail
    assert judge(PROBLEMS["schedule"], tmp_path / "none.py").status == "missing"


def test_start_keeps_your_work_and_your_clock(tmp_path):
    problem = PROBLEMS["schedule"]
    path, new = start(problem, tmp_path, now=1000)
    assert new and "NotImplementedError" in path.read_text()
    path.write_text("mine")
    assert start(problem, tmp_path, now=9000) == (path, False)
    assert path.read_text() == "mine"
    assert minutes_used(problem, tmp_path, now=1000 + 90) == 1.5


def test_check_command_reports_pass_and_failure(tmp_path, capsys):
    shutil.copy(SOLUTIONS / "schedule.py", tmp_path)
    shutil.copy(WRONG / "pack_context__greedy.py", tmp_path / "pack_context.py")
    assert main(["check", "--folder", str(tmp_path), "--problem", "schedule"]) == 0
    assert main(["check", "--folder", str(tmp_path), "--problem", "pack_context"]) == 1
    assert "the best is" in capsys.readouterr().out


@given(st.lists(st.tuples(st.integers(1, 8), st.integers(1, 9)), max_size=7), st.integers(0, 25))
def test_knapsack_matches_brute_force(passages: list[tuple[int, int]], budget: int):
    chosen = pack_context(passages, budget)
    assert sum(passages[i][0] for i in chosen) <= budget
    assert sum(passages[i][1] for i in chosen) == oracles.best_value(passages, budget)


@given(st.text("ab ", max_size=8), st.text("ab ", max_size=8))
def test_diff_rebuilds_both_texts(old: str, new: str):
    steps = edit_script(list(old), list(new))
    assert "".join(w for kind, w in steps if kind != "add") == old
    assert "".join(w for kind, w in steps if kind != "remove") == new


@given(st.lists(st.integers(1, 9), max_size=12), st.integers(0, 30))
def test_window_matches_brute_force(tokens: list[int], limit: int):
    assert longest_window(tokens, limit) == oracles.longest_run(tokens, limit)


def test_late_urgent_job_waits_for_the_running_one():
    jobs = [("report", 1, 0, 10), ("chat", 5, 3, 1), ("batch", 1, 1, 1)]
    assert schedule(jobs) == ["report", "chat", "batch"]


def test_expired_entry_never_pushes_out_a_live_one():
    now = [0.0]
    cache = TTLCache(2, 10, lambda: now[0])
    cache.put("old", 1)
    now[0] = 5
    cache.put("live", 2)
    cache.get("old")  # most recently used, but about to expire
    now[0] = 11
    cache.put("new", 3)
    assert (cache.get("live"), cache.get("old"), len(cache)) == (2, None, 2)


def test_bad_limits_are_refused():
    with pytest.raises(ValueError):
        TTLCache(0, 1, lambda: 0)
    with pytest.raises(ValueError):
        RateLimiter(1, 0, lambda: 0)
