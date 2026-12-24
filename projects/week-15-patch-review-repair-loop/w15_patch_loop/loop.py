"""The loop. Every step reads the journal, does one thing, then writes one event.

The action comes first and the event second. After a crash between the two, the step runs
again, so each action must be safe to repeat.
"""

import hashlib
import json
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .gates import Verdict, path_policy, review, run_checks
from .gitrepo import GitError, Repo, create_origin, open_repos, write_files
from .journal import Event, Journal, JournalError
from .protect import KEY_FILE, hook_script, read_approval, write_approval
from .tasks import Backlog, Feature, Limits, inputs_digest, propose

AGENT, REVIEWER = "patch-agent", "review-bot"
Step = Literal["attempt", "test", "review", "approve", "merge", "stop", "done"]
Observer = Callable[[str, str], None]


def next_step(events: list[Event], limits: Limits) -> tuple[Step, str]:
    """Decide what to do from recorded events only. This is what makes recovery possible."""
    if not events:
        return "attempt", ""
    last = events[-1]
    if last.kind in ("merged", "gave_up"):
        return "done", ""
    if last.kind == "patched":
        return "test", ""
    if last.kind == "approved":
        return "merge", ""
    if last.data["ok"]:
        return ("review", "") if last.kind == "tested" else ("approve", "")
    failures = [str(e.data["fingerprint"]) for e in events if e.data.get("ok") is False]
    recent = failures[-limits.patience :]
    if len(recent) == limits.patience and len(set(recent)) == 1:
        return "stop", f"same failure {limits.patience} times in a row"
    if int(str(last.data["attempt"])) >= limits.max_attempts:
        return "stop", f"reached the limit of {limits.max_attempts} attempts"
    return "attempt", ""


@dataclass
class Run:
    root: Path
    backlog: Backlog
    limits: Limits
    approver: str | None  # None means nobody is at their desk
    journal: Journal
    origin: Repo
    work: Repo
    observe: Observer

    @property
    def run_id(self) -> str:
        return str(self.journal.events[0].data["run_id"])

    def tree(self, feature_id: str) -> Repo:
        return Repo(self.root / "trees" / feature_id, self.root)

    def fresh_worktree(self, feature_id: str) -> Repo:
        """Check out current main in this feature's own worktree and drop earlier leftovers."""
        self.work.git("fetch", "-q", "origin", "main")
        tree = self.tree(feature_id)
        if not tree.path.exists():
            self.work.git("worktree", "prune")
            self.work.git("worktree", "add", "-q", "--detach", str(tree.path), "origin/main")
        tree.git("checkout", "-q", "--force", "-B", f"agent/{feature_id}", "origin/main")
        tree.git("clean", "-q", "-fdx")
        return tree

    def record(self, kind: str, feature: str, **data: str | int | bool | list[str]) -> None:
        self.observe(feature, kind)  # crash tests stop here: action done, event missing
        self.journal.append(kind, feature, **data)

    def judged(self, kind: str, feature: str, attempt: int, verdict: Verdict) -> None:
        self.record(
            kind,
            feature,
            attempt=attempt,
            ok=verdict.ok,
            findings=verdict.findings,
            fingerprint=verdict.fingerprint,
        )

    def work_on(self, feature: Feature) -> str:
        """Drive one feature until it merges, gives up or waits for a person."""
        while True:
            events = self.journal.of(feature.id)
            step, reason = next_step(events, self.limits)
            if step == "done":
                return events[-1].kind
            if step == "stop":
                self.record("gave_up", feature.id, reason=reason)
            elif step == "attempt":
                self.attempt(feature, sum(e.kind in ("patched", "refused") for e in events) + 1)
            elif step == "approve" and self.approver is None:
                return "waiting"
            else:
                patched = next(e for e in reversed(events) if e.kind == "patched")
                attempt, commit = int(str(patched.data["attempt"])), str(patched.data["commit"])
                self.judge(step, feature, attempt, commit)

    def attempt(self, feature: Feature, number: int) -> None:
        patch = propose(feature, number)
        if patch is None:
            self.record("gave_up", feature.id, reason="the agent has nothing more to propose")
            return
        policy = path_policy(patch)
        if not policy.ok:
            self.judged("refused", feature.id, number, policy)
            return
        # Every attempt starts from main, never from the remains of the last failure.
        tree = self.fresh_worktree(feature.id)
        write_files(tree.path, {**patch.files, feature.check_path: feature.check})
        tree.git("add", "--all")
        trailers = f"Run-Id: {self.run_id}\nTask: {feature.id}\nAttempt: {number}"
        tree.git("commit", "-q", "-m", f"{feature.title}\n\n{trailers}", author=AGENT)
        commit = tree.git("rev-parse", "HEAD")
        self.record("patched", feature.id, attempt=number, commit=commit, note=patch.note)

    def judge(self, step: Step, feature: Feature, attempt: int, commit: str) -> None:
        tree = self.tree(feature.id)
        tree.git("checkout", "-q", "--force", commit)
        if step == "test":
            self.judged("tested", feature.id, attempt, run_checks(tree.path))
        elif step == "review":
            changed = tree.git("diff", "--name-only", "HEAD~1", "HEAD", "--", "shop").split()
            files = {name: (tree.path / name).read_text() for name in changed}
            self.judged("reviewed", feature.id, attempt, review(files))
        elif step == "approve" and self.approver:
            self.approve(feature.id, attempt, commit, self.approver)
            self.record("approved", feature.id, commit=commit, approver=self.approver)
        elif step == "merge":
            self.merge(commit)
            self.record("merged", feature.id, commit=commit)

    def approve(self, feature: str, attempt: int, commit: str, approver: str) -> None:
        """Sign who did what. The scripted approver says yes once tests and review are green."""
        evidence = [e.body() for e in self.journal.of(feature) if e.kind in ("tested", "reviewed")]
        record = {
            "commit": commit,
            "tree": self.work.git("rev-parse", f"{commit}^{{tree}}"),
            "parent": self.work.git("rev-parse", f"{commit}^"),
            "run_id": self.run_id,
            "feature": feature,
            "attempt": str(attempt),
            "author": self.work.git("log", "-1", "--format=%an", commit),
            "reviewer": REVIEWER,
            "evidence": hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest(),
            "approver": approver,
        }
        write_approval(self.origin.path, record)

    def merge(self, commit: str) -> None:
        # Ask git before pushing: an earlier process may have pushed and died before writing.
        if not self.origin.contains("main", commit):
            self.work.git("push", "-q", "origin", f"{commit}:refs/heads/main")

    def rollback(self, feature_id: str) -> str:
        """Undo a merged feature with a new commit that passes through the same gate."""
        merged = next(e for e in self.journal.of(feature_id) if e.kind == "merged")
        name = f"revert-{feature_id}"
        tree = self.fresh_worktree(name)
        tree.git("revert", "--no-edit", str(merged.data["commit"]), author=AGENT)
        verdict = run_checks(tree.path)
        if not verdict.ok or self.approver is None:
            raise GitError(f"rollback of {feature_id} is not approved: {verdict.findings}")
        commit = tree.git("rev-parse", "HEAD")
        self.journal.append("patched", name, attempt=1, commit=commit, note="revert")
        self.judged("tested", name, 1, verdict)
        self.approve(name, 1, commit, self.approver)
        self.journal.append("approved", name, commit=commit, approver=self.approver)
        self.merge(commit)
        self.journal.append("merged", name, commit=commit)
        return commit

    def main_commits(self) -> list[str]:
        """Commits on the protected branch after the seed, oldest first."""
        seed = (self.origin.path / "seed").read_text()
        return self.origin.git("rev-list", "--reverse", f"{seed}..main").split()

    def provenance(self) -> list[dict[str, str]]:
        """Check main from outside the loop. Raises if any commit has no valid approval."""
        return [read_approval(self.origin.path, commit) for commit in self.main_commits()]


def open_run(
    root: Path,
    backlog: Backlog,
    limits: Limits,
    approver: str | None = "dana",
    observe: Observer = lambda feature, kind: None,
) -> Run:
    """Start a run in an empty folder, or continue the one that is already there."""
    digest = inputs_digest(backlog, limits)
    journal = Journal(root / "journal.jsonl")
    if journal.events:
        if journal.events[0].data["inputs"] != digest:
            raise JournalError("this folder holds a run with different tasks or limits")
        origin, work = open_repos(root)
    else:
        origin, work = create_origin(root, backlog.base, hook_script())
        key = origin.path / KEY_FILE
        key.touch(mode=0o600)
        key.write_bytes(secrets.token_bytes(32))
        journal.append("started", run_id=f"run-{digest[:8]}", inputs=digest)
    return Run(root, backlog, limits, approver, journal, origin, work, observe)


def run_all(run: Run) -> dict[str, str]:
    return {feature.id: run.work_on(feature) for feature in run.backlog.features}


def crash_at(feature_id: str, kind: str) -> Observer:
    """Kill this process without cleanup, after the action and before its journal event."""

    def observer(feature: str, event: str) -> None:
        if (feature, event) == (feature_id, kind):
            os._exit(75)

    return observer
