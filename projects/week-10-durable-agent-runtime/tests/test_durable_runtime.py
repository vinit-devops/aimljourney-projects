import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w10_durable_runtime.__main__ import main
from w10_durable_runtime.experiments import (
    PROJECT,
    all_visits,
    cancel_at,
    crash_and_recover,
    spawn,
    stale_worker,
    start,
)
from w10_durable_runtime.outside import Outside, Permanent
from w10_durable_runtime.store import (
    LEASE,
    MAX_ATTEMPTS,
    Effect,
    LostLease,
    StepResult,
    Store,
    backoff,
)
from w10_durable_runtime.worker import CRASH_POINTS, EXIT_CODE, Crash, Worker


@pytest.mark.parametrize(
    "point",
    [
        "claimed:1",
        "step_ran:2",
        "mid_commit:6",
        "committed:6",
        "effect_taken:1",
        "effect_sent:1",
        "effect_recorded:1",
        "effect_sent:2",
    ],
)
def test_killed_process_recovers_without_duplicate_effects(point):
    result = crash_and_recover(point)
    assert result.killed
    assert (result.status, result.orders, result.messages) == ("succeeded", 1, 1)
    assert result.checkpoints == 9


def test_every_named_point_is_passed_in_a_normal_run():
    assert {v.split(":")[0] for v in all_visits()} == set(CRASH_POINTS)


def test_receiver_without_keys_acts_twice():
    result = crash_and_recover("effect_sent:1", idempotent=False)
    assert result.orders == 2  # the runtime alone can't prevent this


def test_crash_before_saving_pays_for_the_model_again():
    assert crash_and_recover("step_ran:2").model_calls == 3
    assert crash_and_recover("committed:2").model_calls == 2


def test_nothing_is_saved_when_killed_inside_the_transaction(tmp_path):
    start(tmp_path)
    assert spawn(tmp_path, "mid_commit:6") == EXIT_CODE
    store = Store(tmp_path / "runtime.db")
    # The sixth commit would have saved checkpoint 6 and the order together.
    assert store.run("run-1")["seq"] == 5
    assert len(store.history("run-1")) == 6
    assert store.outgoing("run-1", "place_order") is None


class Killed(BaseException):
    """Stands in for process death, so that hundreds of crashes can run in one test."""


class RaisingCrash(Crash):
    def stop(self) -> None:
        raise Killed


@settings(max_examples=60, deadline=None)
@given(
    crashes=st.lists(
        st.tuples(st.sampled_from(sorted(CRASH_POINTS)), st.integers(1, 4)), max_size=6
    ),
    failures=st.integers(0, 2),
)
def test_any_series_of_crashes_ends_with_one_order_and_one_message(crashes, failures):
    with tempfile.TemporaryDirectory() as name:
        folder, now = Path(name), 0
        start(folder)
        for point, visit in crashes:
            worker = Worker(
                folder, now=now, crash=RaisingCrash(f"{point}:{visit}"), failures=failures
            )
            try:
                worker.run_until_idle()
            except Killed:
                now = worker.now
            worker.store.db.close()
            worker.outside.db.close()
        last = Worker(folder, now=now, failures=failures)
        last.run_until_idle()
        assert last.store.run("run-1")["status"] == "succeeded"
        assert len(last.outside.effects("place_order")) == 1
        assert len(last.outside.effects("send_message")) == 1


def test_only_one_worker_gets_a_run_until_the_lease_ends(tmp_path):
    start(tmp_path)
    a, b = Store(tmp_path / "runtime.db"), Store(tmp_path / "runtime.db")
    first = a.claim("A", now=0)
    assert b.claim("B", now=LEASE - 1) is None
    second = b.claim("B", now=LEASE)
    assert first is not None
    assert second is not None
    assert second.fence == first.fence + 1


def test_saving_a_step_renews_the_lease(tmp_path):
    start(tmp_path)
    store = Store(tmp_path / "runtime.db")
    claim = store.claim("A", now=0)
    assert claim is not None
    store.commit(claim, StepResult(claim.state, "choose"), now=20)
    assert store.claim("B", now=LEASE) is None
    assert store.claim("B", now=20 + LEASE) is not None


def test_stale_worker_is_refused_only_when_fenced():
    fenced, unfenced = stale_worker(True), stale_worker(False)
    assert (fenced.refused, fenced.status_after) == (True, "succeeded")
    assert (unfenced.refused, unfenced.status_after) == (False, "running")


def test_refused_commit_changes_nothing(tmp_path):
    start(tmp_path)
    store = Store(tmp_path / "runtime.db")
    old = store.claim("A", now=0)
    store.claim("B", now=LEASE)
    assert old is not None
    result = StepResult({"x": 1}, "end", [Effect("place_order", {})], {("a", "b"): "c"})
    with pytest.raises(LostLease):
        store.commit(old, result, now=LEASE)
    with pytest.raises(LostLease):
        store.release(old, now=LEASE)
    assert len(store.history("run-1")) == 1
    assert store.outgoing("run-1", "place_order") is None
    assert store.recall("a", "b") is None


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("before the order", ("cancelled", 0, 0)),
        ("while it is being sent", ("cancelled", 1, 1)),
        ("after the order", ("cancelled", 1, 1)),
    ],
)
def test_cancel_undoes_what_was_already_sent(moment, expected):
    assert cancel_at(moment) == expected


def test_finished_run_cannot_be_cancelled(tmp_path):
    start(tmp_path)
    worker = Worker(tmp_path)
    worker.run_until_idle()
    assert not worker.store.request_cancel("run-1")
    assert worker.store.run("run-1")["status"] == "succeeded"


def test_waiting_worker_does_not_spin(tmp_path):
    start(tmp_path)
    worker = Worker(tmp_path, failures=2)
    worker.run_until_idle()
    # One claim to reach the order, one woken by the answer. An early version claimed for ever.
    assert worker.crash.visits["claimed"] == 2


def test_retries_stop_after_the_limit(tmp_path):
    start(tmp_path)
    worker = Worker(tmp_path, failures=99)
    worker.run_until_idle()
    run = worker.store.run("run-1")
    assert (run["status"], run["error"]) == ("failed", "place_order could not be delivered")
    assert worker.outside.total("requests") == MAX_ATTEMPTS
    assert worker.outside.effects("place_order") == []


@given(attempt=st.integers(1, 10), key=st.text(max_size=10))
def test_backoff_grows_and_stays_in_bounds(attempt, key):
    assert 2**attempt <= backoff(attempt, key) < 2 ** (attempt + 1)
    assert backoff(attempt, key) == backoff(attempt, key)


def test_permanent_problem_fails_without_retries(tmp_path):
    start(tmp_path, machine="press-9")  # no part in the catalog fits
    worker = Worker(tmp_path)
    assert worker.run_until_idle() == 0
    assert worker.store.run("run-1")["error"] == "no part left to try"
    assert worker.outside.effects("place_order") == []


def test_receiver_returns_the_first_answer_and_refuses_a_reused_key(tmp_path):
    outside = Outside(tmp_path / "outside.db")
    first = outside.request("k", "place_order", {"part": "A"})
    assert outside.request("k", "place_order", {"part": "A"}) == first
    with pytest.raises(Permanent, match="different request"):
        outside.request("k", "place_order", {"part": "B"})
    assert len(outside.effects("place_order")) == 1


def test_memory_outlives_checkpoints_and_saves_model_calls(tmp_path):
    start(tmp_path)
    Worker(tmp_path).run_until_idle()
    store = Store(tmp_path / "runtime.db")
    store.prune("run-1")
    assert store.history("run-1") == []
    start(tmp_path, "run-2")
    worker = Worker(tmp_path)
    worker.run_until_idle()
    assert worker.outside.total("model calls") == 2  # both from the first run
    assert worker.store.checkpoint("run-2", 1)[1]["from_memory"] is True


def test_outdated_memory_is_checked_like_any_other_input(tmp_path):
    start(tmp_path)
    worker = Worker(tmp_path)
    worker.store.db.execute(
        "INSERT INTO memory VALUES ('pump-4', 'part that fits', 'SEAL-A', 'old')"
    )
    worker.run_until_idle()
    assert worker.outside.effects("place_order") == [{"for": "pump-4", "part": "SEAL-B"}]
    assert worker.store.recall("pump-4", "part that fits") == "SEAL-B"


def test_fork_replays_from_a_checkpoint_and_really_orders_again(tmp_path):
    start(tmp_path)
    worker = Worker(tmp_path)
    worker.run_until_idle()
    assert worker.store.fork("run-1", 5, "run-1b", {"part": "SEAL-C"}, now=0)
    worker.run_until_idle()
    assert [o["part"] for o in worker.outside.effects("place_order")] == ["SEAL-B", "SEAL-C"]
    assert len(worker.store.history("run-1")) == 9  # the original is untouched


def test_starting_a_run_twice_creates_one_run(tmp_path):
    store = Store(tmp_path / "runtime.db")
    assert store.create("r", {"machine": "fan-2"}, "look_up")
    assert not store.create("r", {"machine": "pump-4"}, "look_up")
    assert json.loads(store.history("r")[0]["state"]) == {"machine": "fan-2"}


def test_illegal_status_change_is_refused(tmp_path):
    start(tmp_path)
    store = Store(tmp_path / "runtime.db")
    with pytest.raises(ValueError, match="from succeeded to running"):
        store._move("run-1", "succeeded", "running")
    with pytest.raises(ValueError, match="only a finished run"):
        store.prune("run-1")


def test_two_worker_processes_share_a_queue_safely(tmp_path):
    for n in range(6):
        start(tmp_path, f"run-{n}")
    command = [sys.executable, "-m", "w10_durable_runtime", "worker", str(tmp_path)]
    workers = [subprocess.Popen(command, cwd=PROJECT) for _ in range(2)]
    assert [w.wait(timeout=30) for w in workers] == [0, 0]
    with sqlite3.connect(tmp_path / "runtime.db") as db:
        assert db.execute("SELECT DISTINCT status FROM runs").fetchall() == [("succeeded",)]
    assert len(Outside(tmp_path / "outside.db").effects("place_order")) == 6


def test_command_line_rejects_an_unknown_point(capsys):
    assert main(["crash", "lunch:1"]) == 2
    assert "unknown crash point" in capsys.readouterr().err
