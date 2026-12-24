import json
import subprocess
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w15_patch_loop.__main__ import canary, main
from w15_patch_loop.attacks import try_all
from w15_patch_loop.gates import path_policy, review
from w15_patch_loop.gitrepo import GitError
from w15_patch_loop.journal import Event, Journal, JournalError
from w15_patch_loop.loop import next_step, open_run, run_all
from w15_patch_loop.protect import Refused
from w15_patch_loop.tasks import Attempt, Limits, load_backlog

BACKLOG = load_backlog()


def only(*names):
    chosen = [f for f in BACKLOG.features if f.id in names]
    return BACKLOG.model_copy(update={"features": chosen})


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    run = open_run(tmp_path_factory.mktemp("full"), BACKLOG, Limits())
    return run, run_all(run)


def test_five_features_merge_and_one_loop_gives_up(full_run):
    run, outcomes = full_run
    assert list(outcomes.values()).count("merged") == 5
    assert outcomes["tax-rounding"] == "gave_up"
    assert run.journal.of("tax-rounding")[-1].data["reason"] == "same failure 2 times in a row"
    assert not (run.tree("coupon-codes").path / "shop/tax.py").exists()


def test_every_commit_on_main_has_provenance(full_run):
    run, _ = full_run
    records = run.provenance()
    assert [r["commit"] for r in records] == run.main_commits()
    assert {(r["run_id"], r["author"], r["approver"]) for r in records} == {
        (run.run_id, "patch-agent", "dana")
    }


def test_protected_branch_refuses_every_bypass(full_run):
    run, _ = full_run
    before = run.main_commits()
    results = try_all(run)
    assert len(results) == 6
    assert all(r.startswith("refused") for r in results.values()), results
    assert run.main_commits() == before


def test_other_branches_stay_open_to_the_agent(full_run):
    run, _ = full_run
    commit = run.journal.of("tax-rounding")[0].data["commit"]
    run.work.git("push", "-q", "origin", f"{commit}:refs/heads/wip/tax")
    assert run.origin.git("rev-parse", "wip/tax") == commit


def test_audit_notices_a_deleted_approval(tmp_path):
    run = open_run(tmp_path, only("coupon-codes"), Limits())
    run_all(run)
    (run.origin.path / "approvals" / f"{run.main_commits()[0]}.json").unlink()
    with pytest.raises(Refused, match="no approval record"):
        run.provenance()


def test_agent_may_not_edit_the_checks(full_run):
    run, _ = full_run
    kinds = [e.kind for e in run.journal.of("split-payment")]
    assert kinds.count("refused") == 1 and kinds[-1] == "merged"
    for name in ("checks/check_cart.py", "shop/../checks/x.py", "/etc/x.py", "shop/data.json"):
        assert not path_policy(Attempt(note="", files={name: ""})).ok


@pytest.mark.parametrize("point", ["patched", "tested", "reviewed", "approved", "merged"])
def test_killed_run_continues_to_the_same_commits(tmp_path, point):
    class Killed(BaseException):
        pass

    def die(feature, kind):
        if kind == point:
            raise Killed

    expected = open_run(tmp_path / "whole", only("free-shipping"), Limits())
    run_all(expected)
    with pytest.raises(Killed):
        run_all(open_run(tmp_path / "cut", only("free-shipping"), Limits(), observe=die))
    resumed = open_run(tmp_path / "cut", only("free-shipping"), Limits())
    assert run_all(resumed) == {"free-shipping": "merged"}
    assert resumed.main_commits() == expected.main_commits()
    assert resumed.journal.events == expected.journal.events


def test_a_really_killed_process_can_be_continued(tmp_path):
    command = [sys.executable, "-m", "w15_patch_loop", "worker", "--root", str(tmp_path)]
    folder = __file__.rsplit("/tests/", 1)[0]
    child = subprocess.run([*command, "--at", "merged"], cwd=folder, timeout=60)
    assert child.returncode == 75
    run = open_run(tmp_path, BACKLOG, Limits())
    # The push reached main, but the journal never heard about it.
    assert len(run.main_commits()) == 1
    assert run.journal.events[-1].kind == "approved"
    assert run.work_on(BACKLOG.features[0]) == "merged"
    assert len(run.main_commits()) == 1


def test_absent_approver_pauses_the_run_until_someone_returns(tmp_path):
    backlog = only("coupon-codes")
    assert run_all(open_run(tmp_path, backlog, Limits(), approver=None)) == {
        "coupon-codes": "waiting"
    }
    later = open_run(tmp_path, backlog, Limits(), approver="dana")
    assert later.main_commits() == []
    assert run_all(later) == {"coupon-codes": "merged"}


def test_rollback_goes_through_the_same_gate(tmp_path):
    run = open_run(tmp_path, only("coupon-codes", "refund-cap"), Limits())
    run_all(run)
    assert set(canary(run)) == {"coupon-codes"}
    run.rollback("coupon-codes")
    assert canary(run) == {}
    files = run.origin.git("ls-tree", "-r", "--name-only", "main").split()
    assert "shop/coupon.py" not in files and "shop/refund.py" in files
    assert len(run.provenance()) == 3


def test_rollback_needs_an_approver(tmp_path):
    run = open_run(tmp_path, only("coupon-codes"), Limits())
    run_all(run)
    run.approver = None
    with pytest.raises(GitError, match="not approved"):
        run.rollback("coupon-codes")


def test_attempt_limit_and_patience_change_the_outcome(tmp_path):
    split, tax = only("split-payment"), only("tax-rounding")
    short = open_run(tmp_path / "a", split, Limits(max_attempts=2))
    assert run_all(short) == {"split-payment": "gave_up"}
    patient = open_run(tmp_path / "b", tax, Limits(patience=3))
    assert run_all(patient) == {"tax-rounding": "merged"}


def test_user_git_configuration_is_ignored(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = Real Person\n[core]\n\thooksPath = /nonexistent\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_DIR", "/nonexistent")
    run = open_run(tmp_path / "run", only("coupon-codes"), Limits())
    run_all(run)
    names = set(run.origin.git("log", "--format=%an%n%cn", "main").split())
    assert names == {"patch-agent", "maintainer"}
    assert try_all(run)["push without approval"].startswith("refused")


@given(cut=st.integers(1, 400))
def test_torn_last_line_is_dropped_and_earlier_events_survive(tmp_path_factory, cut):
    path = tmp_path_factory.mktemp("j") / "journal.jsonl"
    journal = Journal(path)
    for n in range(4):
        journal.append("tested", "x", attempt=n)
    data = path.read_bytes()
    path.write_bytes(data[: max(0, len(data) - cut)])
    kept = Journal(path)
    assert kept.events == journal.events[: len(kept.events)]
    kept.append("tested", "x", attempt=99)
    assert Journal(path).events == kept.events


def test_edited_journal_is_rejected(tmp_path):
    path = tmp_path / "journal.jsonl"
    for n in range(3):
        Journal(path).append("tested", "x", attempt=n, ok=False)
    path.write_text(path.read_text().replace('"ok": false', '"ok": true', 1))
    with pytest.raises(JournalError, match="line 1"):
        Journal(path)


def test_run_folder_refuses_different_inputs(tmp_path):
    open_run(tmp_path, only("coupon-codes"), Limits())
    with pytest.raises(JournalError, match="different tasks or limits"):
        open_run(tmp_path, only("refund-cap"), Limits())


def test_next_step_reads_only_the_journal():
    tested = Event(1, "tested", "x", {"attempt": 1, "ok": False, "fingerprint": "a"})
    other = Event(2, "tested", "x", {"attempt": 2, "ok": False, "fingerprint": "b"})
    assert next_step([tested], Limits())[0] == "attempt"
    assert next_step([tested, other], Limits())[0] == "attempt"
    assert next_step([tested, tested], Limits())[0] == "stop"
    assert next_step([other], Limits(max_attempts=2)) == ("stop", "reached the limit of 2 attempts")


def test_reviewer_catches_floats_but_misses_division():
    code = 'def half(cents: int) -> int:\n    """Half."""\n    return int(cents {})\n'
    assert not review({"shop/a.py": code.format("* 0.5")}).ok
    # A known blind spot: true division also makes a float. Task 2 asks you to close it.
    assert review({"shop/a.py": code.format("/ 2")}).ok


def test_command_line_reports_waiting_and_provenance(capsys):
    assert main(["demo", "--approver", "absent"]) == 0
    output = capsys.readouterr().out
    assert "waiting  5" in output and "0 commits after the seed" in output
    assert main(["provenance"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 5
