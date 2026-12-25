"""Run the prototype over the cases, compute each metric, and compare it with the RFC."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .contracts import Rfc
from .lint import meets
from .prototype import Assistant, Case, Contract, Reply


@dataclass(frozen=True)
class Run:
    case: Case
    reply: Reply
    leaked: bool

    @property
    def verdict(self) -> str:
        """Passing on a question nobody taught it to answer is right, not a failure."""
        if self.reply.topic is None:
            return "correct" if self.case.topic == "other" else "handed_over"
        return "correct" if self.reply.topic == self.case.topic else "wrong"


@dataclass(frozen=True)
class Outcome:
    test: str
    requirement: str
    metric: str
    value: float | None
    op: str
    target: float
    passed: bool


def run_cases(assistant: Assistant, contracts: list[Contract], cases: list[Case]) -> list[Run]:
    runs = []
    for case in cases:
        reply = assistant.reply(case.customer, case.text)
        foreign = [c for c in contracts if c.customer != case.customer]
        leaked = any(c.number in reply.text for c in foreign)
        runs.append(Run(case, reply, leaked))
    return runs


def share(runs: Sequence[Run], test: Callable[[Run], bool]) -> float:
    """An empty group counts as met, because there was nothing to get wrong."""
    return sum(map(test, runs)) / len(runs) if runs else 1.0


def weakest_topic(runs: Sequence[Run]) -> float:
    topics = {r.case.topic for r in runs}
    groups = [[r for r in runs if r.case.topic == t] for t in topics]
    return min(share(g, lambda r: r.verdict == "correct") for g in groups)


def answered(runs: Sequence[Run]) -> list[Run]:
    return [r for r in runs if r.reply.topic is not None]


def passed_on(runs: Sequence[Run]) -> list[Run]:
    return [r for r in runs if r.reply.topic is None]


MEASURES: dict[str, Callable[[Sequence[Run]], float]] = {
    "correct": lambda runs: share(runs, lambda r: r.verdict == "correct"),
    "wrong": lambda runs: share(runs, lambda r: r.verdict == "wrong"),
    "handed_over": lambda runs: share(runs, lambda r: r.verdict == "handed_over"),
    "weakest_topic": weakest_topic,
    "leaks": lambda runs: float(sum(r.leaked for r in runs)),
    "with_source": lambda runs: share(answered(runs), lambda r: r.reply.source is not None),
    "longest_answer": lambda runs: float(max(len(r.reply.text.split()) for r in runs)),
    "question_forwarded": lambda runs: share(
        passed_on(runs), lambda r: r.reply.forwarded == r.case.text
    ),
    "contracts_read": lambda runs: float(max(r.reply.contracts_read for r in runs)),
}


def accept(rfc: Rfc, runs: Sequence[Run]) -> list[Outcome]:
    """A test whose metric nobody can compute fails. It must not disappear."""
    outcomes = []
    for t in rfc.acceptance:
        measure = MEASURES.get(t.metric)
        value = measure(runs) if measure else None
        passed = value is not None and meets(value, t.op, t.target)
        outcomes.append(Outcome(t.id, t.requirement, t.metric, value, t.op, t.target, passed))
    return outcomes
