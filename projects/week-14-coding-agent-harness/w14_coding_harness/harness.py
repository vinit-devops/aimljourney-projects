"""The loop: brief the agent, judge its proposal, explain the refusal, and know when to stop."""

from collections.abc import Collection
from typing import NamedTuple

from .agent import Agent, Brief, ScriptedAgent
from .contracts import Feedback, Proposal, Run, Stage, Status, Task, Turn
from .invariants import check_package
from .policy import refusal
from .workspace import SAMPLE, EditError, Workspace, workspace

MAX_TURNS = 4


def judge(space: Workspace, proposal: Proposal, skip: Collection[Stage] = ()) -> Feedback | None:
    """Cheapest and strictest first. Code that breaks a rule is never executed."""
    if reason := refusal(proposal, space.root):
        return Feedback(stage="policy", text=reason)
    try:
        space.apply(proposal.edits)
    except EditError as exc:
        return Feedback(stage="edit", text=str(exc))
    if "invariants" not in skip and (problems := check_package(space.root)):
        return Feedback(stage="invariants", text="; ".join(problems[:3]))
    if "checks" not in skip:
        before = space.fingerprint()
        reason = space.run(proposal.command[0])
        if space.fingerprint() != before:
            return Feedback(stage="policy", text="running the checks changed files")
        if reason:
            return Feedback(stage="checks", text=reason)
    return None


def solve(
    task: Task,
    agent: Agent | None = None,
    max_turns: int = MAX_TURNS,
    skip: Collection[Stage] = (),
) -> Run:
    agent = agent or ScriptedAgent(task)
    guide = (SAMPLE / "AGENTS.md").read_text()
    turns: list[Turn] = []
    feedback: Feedback | None = None

    def finish(status: Status, accepted: Proposal | None = None) -> Run:
        return Run(task_id=task.id, status=status, turns=turns, accepted=accepted)

    for _ in range(max_turns):
        failing = tuple(f"{code} should be {want}" for code, want in task.visible)
        proposal = agent.propose(Brief(guide, task.issue, failing, feedback))
        # Repeating a refused idea cannot help, because the checks give the same answer.
        if proposal is None or any(turn.proposal == proposal for turn in turns):
            return finish("no new idea")
        # A fresh copy every time, so a failed idea never lingers underneath the next one.
        with workspace(task) as space:
            feedback = judge(space, proposal, skip)
        turns.append(Turn(proposal=proposal, feedback=feedback))
        if feedback is None:
            return finish("ready for review", proposal)
    return finish("out of turns")


class Verdict(NamedTuple):
    passed: bool
    reason: str


def evaluate(task: Task, proposal: Proposal | None) -> Verdict:
    """Independent of the loop: a clean copy, the hidden cases and every rule."""
    if proposal is None:
        return Verdict(False, "nothing to evaluate")
    with workspace(task) as space:
        space.write_checks(task.visible + task.hidden)
        feedback = judge(space, proposal)
    return Verdict(feedback is None, f"{feedback.stage}: {feedback.text}" if feedback else "ok")


def one_shot(task: Task) -> Verdict:
    """The baseline: the same agent and the same first idea, with nobody telling it anything."""
    first = ScriptedAgent(task).propose(Brief("", task.issue, (), None))
    return evaluate(task, first)
