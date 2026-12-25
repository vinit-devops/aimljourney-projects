import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w37_change_approvals.__main__ import main
from w37_change_approvals.audit import Checkpoint, checkpoint, record, rows, verify
from w37_change_approvals.bank import Bank
from w37_change_approvals.changes import Blocked, Changes
from w37_change_approvals.db import connect, transaction
from w37_change_approvals.experiments import attack_log, crash_at, new_company, storm
from w37_change_approvals.ledger import balance, post, total
from w37_change_approvals.payments import POINTS, Payment, Payments, Refused

PROJECT = Path(__file__).parent.parent  # Lets a child process import the package.


@pytest.fixture
def db():
    made = new_company()
    yield made
    made.close()


@pytest.fixture
def changes(db):
    made = Changes(db)
    made.propose("CR", "nadia", "payout_limit_cents", 200_000, "more couriers")
    made.submit("CR", "nadia")
    return made


def saved(payments: Payments) -> Payment:
    payment = payments.get("k")
    assert payment is not None
    return payment


def limit(db) -> int:
    return db.execute("SELECT value FROM settings").fetchone()[0]


def test_replay_returns_the_result_without_paying_again(db):
    bank = Bank(":memory:")
    payments = Payments(db, bank)
    results = {payments.pay("k", "courier", 500, "omar") for _ in range(5)}
    assert len(results) == 1
    assert bank.paid() == (1, 500)
    assert balance(db, "payee:courier") == 500


def test_key_cannot_be_reused_for_another_payment(db):
    payments = Payments(db, Bank(":memory:"))
    payments.pay("k", "courier", 500, "omar")
    with pytest.raises(Refused, match="different payment"):
        payments.pay("k", "courier", 501, "omar")
    assert saved(payments).cents == 500


@pytest.mark.parametrize(
    ("cents", "reason"), [(0, "positive"), (-5, "positive"), (100_001, "over the limit")]
)
def test_refused_payment_moves_nothing_but_is_logged(db, cents, reason):
    bank = Bank(":memory:")
    with pytest.raises(Refused, match=reason):
        Payments(db, bank).pay("k", "courier", cents, "omar")
    assert bank.paid() == (0, 0)
    assert balance(db, "cash") == 5_000_000
    assert rows(db)[-1][3] == "payment.refused"


def test_money_in_transit_cannot_be_spent_twice(db):
    with transaction(db):
        post(db, "spend", {"cash": -4_950_000, "owner": 4_950_000})
    payments = Payments(db, Bank(":memory:", lambda: "lost request"))
    assert payments.pay("a", "courier", 40_000, "omar").state == "sending"
    with pytest.raises(Refused, match="not enough cash"):
        payments.pay("b", "courier", 40_000, "omar")


def test_declined_payment_returns_the_money(db):
    payments = Payments(db, Bank(":memory:", lambda: "declined"))
    assert payments.pay("k", "courier", 500, "omar").state == "declined"
    assert (balance(db, "cash"), balance(db, "in transit")) == (5_000_000, 0)


def test_lost_answer_is_settled_by_asking_the_bank(db):
    bank = Bank(":memory:", lambda: "lost answer")
    payments = Payments(db, bank)
    assert payments.pay("k", "courier", 500, "omar").state == "sending"
    assert payments.reconcile() == {"paid": 1, "declined": 0, "still unknown": 0}
    assert payments.reconcile() == {"paid": 0, "declined": 0, "still unknown": 0}
    assert bank.paid() == (1, 500)


def test_outcome_stays_unknown_while_the_bank_is_unreachable(db):
    payments = Payments(db, Bank(":memory:", lambda: "lost request"))
    payments.pay("k", "courier", 500, "omar")
    assert payments.reconcile()["still unknown"] == 1
    assert saved(payments).state == "sending"
    assert balance(db, "in transit") == 500


@pytest.mark.parametrize("point", POINTS)
def test_crash_and_recovery_pay_exactly_once(point, tmp_path):
    result = crash_at(point, tmp_path)
    assert (result.after, result.transfers) == ("paid", 1)


@pytest.mark.parametrize("point", POINTS)
def test_killed_process_recovers_from_disk(point, tmp_path):
    code = (
        "import os, sys\n"
        "from w37_change_approvals.bank import Bank\n"
        "from w37_change_approvals.experiments import new_company\n"
        "from w37_change_approvals.payments import Payments\n"
        "folder, point = sys.argv[1:]\n"
        "stop = lambda here: os._exit(9) if here == point else None\n"
        "Payments(new_company(folder + '/a'), Bank(folder + '/b'), stop)"
        ".pay('k', 'courier', 500, 'omar')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), point], cwd=PROJECT, timeout=60
    )
    assert done.returncode == 9
    db, bank = connect(tmp_path / "a"), Bank(tmp_path / "b")
    Payments(db, bank).reconcile()
    assert saved(Payments(db, bank)).state == "paid"
    assert bank.paid() == (1, 500)
    assert balance(db, "in transit") == total(db) == 0
    assert verify(db) is None
    db.close()
    bank.db.close()


@settings(max_examples=20, deadline=None)
@given(count=st.integers(1, 15), trouble=st.floats(0, 0.8), seed=st.integers(0, 999))
def test_one_key_per_payout_never_overpays(count, trouble, seed):
    _, owned = storm(count, trouble, seed)
    assert (owned.transfers, owned.overpaid_cents) == (count, 0)


def test_retrying_without_a_reference_overpays():
    naive, _ = storm(100, 0.3, 1)
    assert naive.transfers > naive.wanted
    assert naive.overpaid_cents > 0


def test_ledger_rejects_unbalanced_repeated_and_changed_entries(db):
    with pytest.raises(ValueError, match="doesn't balance"), transaction(db):
        post(db, "x", {"cash": 5, "owner": -4})
    with pytest.raises(sqlite3.IntegrityError), transaction(db):
        post(db, "opening", {"cash": 5, "owner": -5})
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE entries SET cents = 1")
    assert total(db) == 0


def test_author_cannot_approve_and_the_attempt_is_logged(db, changes):
    with pytest.raises(Blocked, match="own change"):
        changes.approve("CR", "nadia")
    assert rows(db)[-1][2:4] == ("nadia", "change.approve.blocked")


def test_policy_violations_block_the_change(db, changes):
    with pytest.raises(Blocked, match=r"0 of 1 approvals.*no passing check"):
        changes.apply("CR", "release-bot")
    assert limit(db) == 100_000


def test_edit_after_approval_makes_the_approval_worthless(db, changes):
    changes.run_check("CR")
    changes.approve("CR", "omar")
    changes.edit("CR", "nadia", 240_000)
    with pytest.raises(Blocked, match="1 for an older text"):
        changes.apply("CR", "release-bot")
    changes.edit("CR", "nadia", 200_000)  # Back to the text that Omar really read.
    assert changes.apply("CR", "release-bot")


def test_risky_change_needs_two_people_and_finance(changes):
    changes.edit("CR", "nadia", 300_000)
    changes.run_check("CR")
    changes.approve("CR", "omar")
    changes.approve("CR", "omar")  # The same person twice is still one person.
    problems = changes.violations(changes.get("CR"))
    assert problems == ["1 of 2 approvals", "a risky change needs someone from finance"]
    changes.approve("CR", "lena")
    assert changes.violations(changes.get("CR")) == []


def test_change_applies_once_and_old_drafts_go_stale(db, changes):
    changes.propose("LATE", "omar", "payout_limit_cents", 50_000, "less risk")
    changes.submit("LATE", "omar")
    for name, reviewer in (("CR", "omar"), ("LATE", "nadia")):
        changes.run_check(name)
        changes.approve(name, reviewer)
    assert changes.apply("CR", "release-bot")
    assert not changes.apply("CR", "release-bot")
    assert db.execute("SELECT value, version FROM settings").fetchone() == (200_000, 2)
    with pytest.raises(Blocked, match="setting changed since"):
        changes.apply("LATE", "release-bot")


def test_closed_change_cannot_move_again(db, changes):
    changes.close("CR", "lena", "rejected")
    with pytest.raises(Blocked, match="rejected can't become in review"):
        changes.submit("CR", "nadia")
    with pytest.raises(Blocked, match="only the author can edit"):
        changes.edit("CR", "nadia", 1)
    assert limit(db) == 100_000


def test_checkpoint_catches_what_the_chain_alone_misses(db, changes):
    Payments(db, Bank(":memory:")).pay("k", "courier", 500, "omar")
    results = {r.name: (r.alone, r.with_checkpoint) for r in attack_log(db)}
    assert results.pop("nothing") == (None, None)
    missed = {name for name, (alone, _) in results.items() if alone is None}
    assert missed == {"cut off the last two entries", "change an amount, recompute all"}
    assert all(caught for _, caught in results.values())


def test_growing_log_still_matches_an_old_checkpoint(db, changes):
    old = checkpoint(db)
    with transaction(db):
        record(db, "omar", "note", "x")
    assert verify(db, old) is None
    assert verify(db, Checkpoint(99, "0")) is not None


def test_audit_entry_disappears_with_a_failed_action(db):
    before = len(rows(db))
    with pytest.raises(ZeroDivisionError), transaction(db):
        record(db, "omar", "note", "x")
        _ = 1 / 0
    assert len(rows(db)) == before
    with pytest.raises(RuntimeError, match="share the transaction"):
        record(db, "omar", "note", "x")
    with pytest.raises(RuntimeError, match="another owner"), transaction(db), transaction(db):
        pass


def test_command_line_rejects_impossible_values(capsys):
    assert main(["storm", "--trouble", "1"]) == 2
    assert "trouble" in capsys.readouterr().err
    assert main(["change", "--value", "2000000"]) == 0
    assert "no passing check" in capsys.readouterr().out
