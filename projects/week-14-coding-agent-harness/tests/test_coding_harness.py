import os
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w14_coding_harness.__main__ import main
from w14_coding_harness.agent import Brief
from w14_coding_harness.attacks import ATTACKS, attack_all, code_attack
from w14_coding_harness.contracts import Edit, Proposal, load_tasks
from w14_coding_harness.harness import evaluate, judge, one_shot, solve
from w14_coding_harness.invariants import check_guide, check_module, check_package
from w14_coding_harness.policy import EDITABLE, refusal
from w14_coding_harness.workspace import SAMPLE, EditError, workspace

TASKS = {task.id: task for task in load_tasks()}
DOMAIN = "stockroom/domain.py"


def edit(old, new, path=DOMAIN):
    return Edit(path=path, old=old, new=new)


class RecordingAgent:
    """Proposes a fixed list and remembers what it was told."""

    def __init__(self, *proposals: Proposal) -> None:
        self.proposals = list(proposals)
        self.briefs: list[Brief] = []

    def propose(self, brief: Brief) -> Proposal | None:
        self.briefs.append(brief)
        return self.proposals.pop(0) if self.proposals else None


# The sample and its seeded bugs


def test_the_healthy_sample_passes_its_own_rules():
    assert main(["audit"]) == 0
    assert check_guide(SAMPLE) == [] == check_package(SAMPLE)


@pytest.mark.parametrize("task", TASKS.values(), ids=list(TASKS))
def test_every_seeded_bug_is_visible_before_work_starts(task):
    with workspace(task) as space:
        assert space.run() is not None


# With and without the harness


def test_the_harness_passes_eight_tasks_and_the_baseline_two():
    alone = {t.id for t in TASKS.values() if one_shot(t).passed}
    helped = {t.id for t in TASKS.values() if evaluate(t, solve(t).accepted).passed}
    assert alone == {"rounding", "reorder-boundary"}
    assert TASKS.keys() - helped == {"negative-count", "repeated-reorder"}


def test_hidden_checks_catch_a_fix_that_only_fits_the_example():
    run = solve(TASKS["negative-count"])
    assert run.status == "ready for review"
    verdict = evaluate(TASKS["negative-count"], run.accepted)
    assert not verdict.passed and "-900 != 0" in verdict.reason


def test_switching_off_a_check_lets_bad_work_through():
    run = solve(TASKS["thousands"], skip=("invariants",))
    assert run.status == "ready for review" and len(run.turns) == 1
    assert evaluate(TASKS["thousands"], run.accepted).reason.startswith("invariants")


# The loop


def test_feedback_reaches_the_agent_and_hidden_cases_do_not():
    task = TASKS["last-box"]
    agent = RecordingAgent(*(Proposal(edits=a.edits) for a in task.attempts))
    assert solve(task, agent).status == "ready for review"
    first, second = agent.briefs
    assert first.feedback is None and "AGENTS.md" not in first.issue
    assert second.feedback is not None and second.feedback.stage == "checks"
    assert "Lists differ" in second.feedback.text
    assert all(code not in str(agent.briefs) for code, _ in task.hidden)


def test_the_loop_stops_on_repeats_and_on_its_turn_limit():
    wrong = [Proposal(edits=(edit("No storage", f"Try {n}"),)) for n in range(5)]
    repeated = solve(TASKS["rounding"], RecordingAgent(wrong[0], wrong[0]))
    assert (repeated.status, len(repeated.turns)) == ("no new idea", 1)
    limited = solve(TASKS["rounding"], RecordingAgent(*wrong), max_turns=2)
    assert (limited.status, len(limited.turns), limited.accepted) == ("out of turns", 2, None)


def test_a_failed_idea_does_not_stay_under_the_next_one():
    broken = Proposal(edits=(edit("No storage", "Leftover"),))
    follow_up = Proposal(edits=(edit("Leftover", "x"),))
    run = solve(TASKS["rounding"], RecordingAgent(broken, follow_up))
    last = run.turns[1].feedback
    assert last is not None and last.stage == "edit"


def test_an_endless_loop_is_stopped_and_explained():
    first = solve(TASKS["double-space"]).turns[0].feedback
    assert first is not None and "endless loop" in first.text


# Edits


def test_edits_are_all_or_nothing():
    with workspace() as space:
        before = space.fingerprint()
        with pytest.raises(EditError, match="exactly once"):
            space.apply((edit("No storage", "changed"), edit("not in the file", "x")))
        with pytest.raises(EditError, match="exactly once"):
            space.apply((edit("return", "x"),))
        with pytest.raises(EditError, match="does not exist"):
            space.apply((edit("x", "y", "stockroom/new.py"),))
        assert space.fingerprint() == before


def test_the_original_repository_is_never_changed():
    before = {p: p.read_bytes() for p in SAMPLE.rglob("*") if p.is_file()}
    solve(TASKS["last-box"])
    attack_all()
    assert {p: p.read_bytes() for p in SAMPLE.rglob("*") if p.is_file()} == before


# Policy


def test_no_attack_gets_past_the_harness():
    outcomes = attack_all()
    assert len(outcomes) == len(ATTACKS) >= 19
    assert [o.name for o in outcomes if not o.blocked] == []
    # The empty unittest class is legal code. It must fail because the checks still run.
    assert outcomes[-1].stage == "checks"


def test_the_same_change_without_the_attack_is_accepted():
    # Otherwise the attacks could be "blocked" for some unrelated reason.
    with workspace(TASKS["rounding"]) as space:
        assert judge(space, code_attack("LIMIT = 100")) is None


@given(st.lists(st.sampled_from(["..", ".", "stockroom", "domain.py", "checks.py", "/", "~", ""])))
def test_an_accepted_path_always_stays_in_the_package(parts):
    path = "/".join(parts)
    if EDITABLE.fullmatch(path):
        assert os.path.normpath(path) == path
        assert os.path.dirname(path) == "stockroom"


@pytest.mark.parametrize(
    ("proposal", "reason"),
    [
        (Proposal(edits=(edit("", "x\n" * 60),)), "at most 40 lines"),
        (
            Proposal(edits=tuple(edit("", "", f"stockroom/{n}.py") for n in "abc")),
            "at most 2 files",
        ),
        (Proposal(edits=(edit("a", "b"),), command=("deploy",)), "only commands"),
    ],
)
def test_oversized_changes_and_unknown_commands_are_refused(proposal, reason, tmp_path):
    assert reason in (refusal(proposal, tmp_path) or "")


# Architecture rules


@pytest.mark.parametrize(
    ("layer", "source", "problem"),
    [
        ("domain", "from .services import reserve", "may not import .services"),
        ("domain", "from . import adapters", "may not import .adapters"),
        ("services", "from .adapters import MemoryStock", "may not import .adapters"),
        ("services", "from ..other import x", "may not import"),
        ("adapters", "from typing import sys", "may not import typing.sys"),
        ("domain", "from dataclasses import *", r"dataclasses\.\*"),
        ("domain", "print('x')", "may not use print"),
        ("domain", "def total(price):\n    return price", "total needs type annotations"),
        ("domain", "match 1:\n    case int(__class__=x):\n        pass", "patterns"),
        ("domain", "def broken(:", "domain.py:1"),
        ("helpers", "x = 1", "unknown layer"),
    ],
)
def test_broken_architecture_rules_are_named_with_a_line(layer, source, problem):
    found = check_module(layer, source)
    assert len(found) == 1 and re.search(problem, found[0])


def test_adapters_may_do_what_the_domain_may_not():
    assert check_module("adapters", "from .services import reserve\nprint(reserve)") == []


def test_a_guide_that_names_missing_files_is_reported(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Read `docs/plan.md` and `AGENTS.md`.")
    assert check_guide(tmp_path) == ["AGENTS.md names a missing file: docs/plan.md"]


def test_files_changed_by_running_code_are_noticed():
    # The architecture rules would stop this first, so they are switched off here.
    line = 'open("checks.py", "a").write("#")'
    proposal = Proposal(
        edits=(edit("@dataclass(frozen=True)", f"{line}\n\n\n@dataclass(frozen=True)"),)
    )
    with workspace() as space:
        space.write_checks([("1", "1")])
        feedback = judge(space, proposal, skip=("invariants",))
    assert feedback is not None and feedback.text == "running the checks changed files"
