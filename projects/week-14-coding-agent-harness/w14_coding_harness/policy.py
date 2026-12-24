"""What the agent may touch and run. An allowlist: anything not named here is refused."""

import re
from pathlib import Path

from .contracts import Proposal

EDITABLE = re.compile(r"stockroom/[a-z_]+\.py", re.ASCII)
# The agent picks a name. The harness owns the command line, so there is nothing to inject into.
COMMANDS = {"check": ("-m", "unittest", "checks", "task_checks")}
MAX_FILES = 2
MAX_NEW_LINES = 40


def refusal(proposal: Proposal, root: Path) -> str | None:
    """Return the reason a proposal may not proceed, or None."""
    for edit in proposal.edits:
        # fullmatch on the raw text leaves no room for "..", absolute paths or odd spellings.
        if not EDITABLE.fullmatch(edit.path):
            return f"you may only edit modules in stockroom/, not {edit.path!r}"
        target = root / edit.path
        if target.resolve() != root.resolve() / edit.path:
            return f"{edit.path!r} leads somewhere else"
    if len({edit.path for edit in proposal.edits}) > MAX_FILES:
        return f"change at most {MAX_FILES} files at a time"
    if sum(edit.new.count("\n") + 1 for edit in proposal.edits) > MAX_NEW_LINES:
        return f"write at most {MAX_NEW_LINES} lines at a time"
    if len(proposal.command) != 1 or proposal.command[0] not in COMMANDS:
        return f"the only commands are: {', '.join(COMMANDS)}"
    return None
