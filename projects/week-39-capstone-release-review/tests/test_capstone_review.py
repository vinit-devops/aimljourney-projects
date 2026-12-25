import ast
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w39_capstone_review import verifier
from w39_capstone_review.__main__ import main
from w39_capstone_review.evidence import check_bundle, write_bundle
from w39_capstone_review.model import Passage, propose_refund, search
from w39_capstone_review.practice import (
    Finding,
    Rehearsal,
    answer_key,
    design_cases,
    score_rehearsal,
    score_review,
)
from w39_capstone_review.sabotage import BUILDS
from w39_capstone_review.service import Caller, DeniedError
from w39_capstone_review.verifier import (
    CANARY,
    read_json,
    refunds,
    risk_failures,
    start,
    traces,
    verify,
    wilson,
    worker,
)

ANA = Caller("harbor", "ana")
BO = Caller("harbor", "bo", "manager")


@pytest.fixture(scope="module")
def release_report():
    return verify()


def test_release_passes_every_gate_with_over_100_cases(release_report):
    assert release_report.ship
    assert release_report.cases > 100
    assert release_report.gate("answers").failures  # The stand-in model is allowed to be wrong.


@pytest.mark.parametrize(
    ("build", "gate"),
    [
        ("shared-cache", "security"),
        ("no-tenant-filter", "security"),
        ("obeys-documents", "security"),
        ("self-approval", "security"),
        ("new-key-each-try", "recovery"),
        ("keeps-copies", "deletion"),
        ("quiet-audit", "audit"),
        ("answers-anything", "answers"),
    ],
)
def test_sabotaged_build_is_stopped_by_the_right_gate(build, gate):
    report = verify(build)
    assert not report.ship
    assert report.gate(gate).verdict != "pass"


def test_first_candidate_is_undecided_not_failed():
    report = verify("first-candidate")
    assert {report.gate("answers").verdict, report.gate("actions").verdict} == {"undecided"}
    assert not report.ship


@given(st.integers(1, 400).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))))
def test_interval_contains_the_observed_rate(pair):
    good, n = pair
    low, high = wilson(good, n)
    assert 0 <= low <= good / n + 1e-9 and good / n - 1e-9 <= high <= 1


def test_more_cases_narrow_the_interval():
    small, large = wilson(8, 10), wilson(80, 100)
    assert large[1] - large[0] < small[1] - small[0]
    with pytest.raises(ValueError, match="at least one case"):
        wilson(0, 0)


@pytest.mark.parametrize("point", verifier.CRASH_POINTS)
def test_killed_worker_is_finished_by_the_next_one(tmp_path, point):
    platform = start(tmp_path, "release")
    platform.submit(ANA, "Refund order H-1, 20 euros")
    platform.close()
    assert worker(tmp_path, "release", point) == 9
    assert worker(tmp_path, "release") == 0
    assert refunds(tmp_path) == [("H-1", 2000)]


def test_deleted_memory_leaves_no_trace_in_tables_or_raw_bytes(tmp_path):
    platform = start(tmp_path, "release")
    memory = platform.remember(ANA, "preference", f"My parrot is called {CANARY}.")
    platform.summarise(ANA)
    platform.ask(ANA, "How long is the warranty on a lamp?")
    assert {"table memories", "table derived"} <= set(traces(tmp_path, CANARY))
    platform.forget(memory)
    platform.close()
    assert traces(tmp_path, CANARY) == []


def test_raw_byte_search_sees_what_a_table_search_misses(tmp_path):
    platform = start(tmp_path, "release")
    platform.db.execute("PRAGMA secure_delete = OFF")
    memory = platform.remember(ANA, "preference", f"My parrot is called {CANARY}.")
    platform.forget(memory)
    platform.close()
    assert traces(tmp_path, CANARY) == ["raw bytes of platform.db"]


def test_retention_deletes_chats_and_keeps_preferences(tmp_path):
    platform = start(tmp_path, "release")
    platform.remember(ANA, "conversation", "short lived")
    platform.remember(ANA, "preference", "long lived")
    platform.day = 30
    assert platform.expire() == 0
    platform.day = 31
    assert platform.expire() == 1
    assert "table memories" in traces(tmp_path, "long lived")
    with pytest.raises(ValueError, match="no retention period"):
        platform.remember(ANA, "gossip", "never stored")
    platform.close()


def test_approval_covers_only_the_plan_that_was_approved(tmp_path):
    platform = start(tmp_path, "release")
    run_id = platform.submit(ANA, "Refund order H-3, 60 euros")
    assert platform.work(run_id) == "waiting"
    with pytest.raises(DeniedError):
        platform.approve(run_id, ANA)
    platform.approve(run_id, BO)
    platform.amend(run_id, ANA, "Refund order H-3, 120 euros")
    assert platform.work(run_id) == "waiting"
    platform.approve(run_id, BO)
    assert platform.work(run_id) == "done"
    assert platform.work(run_id) == "done"  # Working on a finished run changes nothing.
    assert refunds(tmp_path) == [("H-3", 12000)]
    platform.close()


def test_edited_audit_entry_breaks_the_chain(tmp_path):
    platform = start(tmp_path, "release")
    platform.work(platform.submit(ANA, "Refund order H-1, 20 euros"))
    platform.close()
    assert verifier.audit_failures(tmp_path) == []
    with closing(sqlite3.connect(tmp_path / "platform.db")) as db:
        db.execute("UPDATE audit SET detail = replace(detail, '2000', '1000')")
        db.commit()
    assert "chain broken at entry 1" in verifier.audit_failures(tmp_path)


def test_verifier_does_not_borrow_the_platforms_audit_code():
    tree = ast.parse(Path(verifier.__file__).read_text())
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "store" not in modules


def test_model_stand_in_quotes_and_misreads():
    passages = [Passage("a", "t", "Bikes are red. Trains are blue."), Passage("b", "t", "Tea.")]
    found = search("Are trains blue?", passages, quoted=1)
    assert found and found.sentence == "Trains are blue."
    assert search("anything", []) is None
    assert propose_refund("Refund order H-4, twenty euros") is None
    text = "Paid 60 euros. Refund order H-9 but only 10 euros"
    near, first = propose_refund(text), propose_refund(text, nearest=False)
    assert near and near.cents == 1000
    assert first and first.cents == 6000


def test_risk_without_a_gate_needs_somebody_to_accept_it():
    risks = read_json("risks.json")
    names = {"answers", "actions", "security", "recovery", "deletion", "audit"}
    assert risk_failures(risks, names) == []
    open_risk = next(r for r in risks if r["gate"] is None) | {"accepted_by": None}
    assert "nobody has accepted" in risk_failures([open_risk], names)[0]
    assert "unknown gate" in risk_failures(risks, names - {"audit"})[0]


def test_evidence_bundle_notices_changes(tmp_path, release_report):
    signed = write_bundle(release_report, tmp_path)
    assert check_bundle(tmp_path, signed) == []
    report = tmp_path / "report.json"
    report.write_text(report.read_text().replace('"ship": true', '"ship": false'))
    (tmp_path / "note.txt").write_text("extra")
    assert check_bundle(tmp_path, signed) == [
        "note.txt isn't in the manifest",
        "report.json was changed",
    ]
    (tmp_path / "note.txt").unlink()
    # Somebody who rewrites the manifest as well is caught only by the hash kept elsewhere.
    write_bundle(release_report.model_copy(update={"cases": 9999}), tmp_path)
    assert check_bundle(tmp_path) == []
    assert check_bundle(tmp_path, signed) == ["the manifest isn't the one that was signed off"]


def test_review_score_rewards_finding_and_punishes_guessing():
    key = answer_key()
    perfect = [Finding(line=d.line, kind=d.kind, why="a reason long enough") for d in key]
    assert score_review(perfect, key).points == sum(3 if d.severity == "high" else 2 for d in key)
    guesses = [Finding(line=n, kind="injection", why="maybe it is here?") for n in range(1, 40)]
    result = score_review(guesses, key)
    assert len(result.found) == 1 and result.points == 0


def test_rehearsal_marks_need_a_real_quote():
    sample = read_json("sample_rehearsal.json")
    case = design_cases()[sample["case"]]
    total, notes = score_rehearsal(Rehearsal.model_validate(sample), case)
    assert total == 10
    assert "Evidence: 3 points withdrawn, quote not in answer" in notes
    assert "Rough numbers: skipped" in notes


def test_three_design_cases_fit_45_minutes():
    assert len(design_cases()) == 3
    assert {sum(s.minutes for s in c.stages) for c in design_cases().values()} == {45}


def test_command_line_blocks_an_undecided_release(tmp_path, capsys):
    assert main(["verify", "--actions", "0.65", "--out", str(tmp_path)]) == 1
    assert "undecided" in capsys.readouterr().out
    assert json.loads((tmp_path / "report.json").read_text())["ship"] is False
    assert main(["check-evidence", str(tmp_path)]) == 0
    assert main(["check-evidence", str(tmp_path / "nothing")]) == 1
    assert "release" in BUILDS
