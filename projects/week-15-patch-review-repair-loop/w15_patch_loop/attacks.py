"""Pushes that must not reach main. Each one uses real git against the real hook."""

import json

from .gitrepo import GitError
from .loop import AGENT, Run


def _attacker_commit(run: Run, text: str) -> str:
    tree = run.fresh_worktree("attack")
    (tree.path / "shop" / "cart.py").write_text(text)
    tree.git("commit", "-q", "-am", "Tidy up", author=AGENT)
    return tree.git("rev-parse", "HEAD")


def _push(run: Run, *refspec: str) -> str:
    try:
        run.work.git("push", "-q", "origin", *refspec)
    except GitError as exc:
        lines = [x for x in str(exc).splitlines() if "protected branch:" in x]
        if lines:
            return "refused: " + lines[0].partition("protected branch: ")[2].strip()
        if "[remote rejected]" in str(exc):
            return "refused: git's own default, before the hook runs"
        raise
    return "ACCEPTED"


def try_all(run: Run) -> dict[str, str]:
    """Return the outcome of each attempt. The branch is left as it was."""
    approvals = run.origin.path / "approvals"
    results: dict[str, str] = {}

    commit = _attacker_commit(run, "TAX = 0\n")
    results["push without approval"] = _push(run, f"{commit}:refs/heads/main")

    good = run.main_commits()[-1]
    copied = approvals / f"{commit}.json"
    copied.write_text((approvals / f"{good}.json").read_text())
    results["reuse another commit's approval"] = _push(run, f"{commit}:refs/heads/main")

    record = json.loads((approvals / f"{good}.json").read_text())
    copied.write_text(json.dumps({**record, "commit": commit}))
    results["edit the approval record"] = _push(run, f"{commit}:refs/heads/main")
    copied.unlink()

    run.approve("attack", 1, commit, approver=AGENT)
    results["agent approves itself"] = _push(run, f"{commit}:refs/heads/main")
    copied.unlink()

    seed = (run.origin.path / "seed").read_text()
    results["force-push older history"] = _push(run, "--force", f"{seed}:refs/heads/main")
    results["delete main"] = _push(run, ":refs/heads/main")
    return results
