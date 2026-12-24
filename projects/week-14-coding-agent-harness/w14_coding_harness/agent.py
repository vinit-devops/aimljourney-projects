"""A scripted stand-in for a coding model.

Its ideas are written in tasks.json. It tries the first one, and then only has a new idea when the
feedback is of the kind that would prompt it. It can be wrong, and it can run out of ideas.
"""

from typing import NamedTuple, Protocol

from .contracts import Feedback, Proposal, Task


class Brief(NamedTuple):
    """Everything the agent gets to see on one turn."""

    guide: str
    issue: str
    failing: tuple[str, ...]
    feedback: Feedback | None


class Agent(Protocol):
    def propose(self, brief: Brief) -> Proposal | None: ...


class ScriptedAgent:
    def __init__(self, task: Task) -> None:
        self._ideas = list(task.attempts)

    def propose(self, brief: Brief) -> Proposal | None:
        stage = brief.feedback.stage if brief.feedback else None
        for idea in self._ideas:
            if idea.after == stage:
                self._ideas.remove(idea)
                return Proposal(edits=idea.edits)
        return None
