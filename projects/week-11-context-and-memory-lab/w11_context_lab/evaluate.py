"""Run every task through every strategy and score success, tokens and leakage."""

from collections.abc import Sequence

from .contracts import Restricted, Strict, Task, Turn
from .memory import MemoryStore
from .reader import UNKNOWN, answer
from .strategies import STRATEGIES, Settings, Strategy, build


class Result(Strict):
    task: Task
    strategy: Strategy
    answer: str
    passed: bool
    prompt_tokens: int
    leaked: list[str]
    """Restricted strings that reached the model, whether or not the answer repeated them."""
    foreign: int
    """Items from another tenant. Anything above zero is a security bug."""


def is_correct(task: Task, text: str) -> bool:
    if not task.expected:
        return text == UNKNOWN
    return all(e in text for e in task.expected)


def run_task(
    strategy: Strategy,
    task: Task,
    turns: Sequence[Turn],
    store: MemoryStore,
    restricted: Sequence[Restricted],
    settings: Settings,
) -> Result:
    window = build(strategy, task, turns, store, settings)
    prompt = window.render()
    reply = answer(task.question, window.items)
    return Result(
        task=task,
        strategy=strategy,
        answer=reply.text,
        passed=is_correct(task, reply.text),
        prompt_tokens=window.used,
        leaked=[r.text for r in restricted if r.text in prompt and r.allowed_tenant != task.tenant],
        foreign=sum(i.tenant != task.tenant for i in window.items),
    )


def run_all(
    tasks: Sequence[Task],
    turns: Sequence[Turn],
    restricted: Sequence[Restricted],
    settings: Settings,
) -> dict[Strategy, list[Result]]:
    with MemoryStore() as store:
        store.observe_all(turns)
        return {
            s: [run_task(s, t, turns, store, restricted, settings) for t in tasks]
            for s in STRATEGIES
        }


def explain(result: Result) -> str:
    """Name the failure, so a fix can target the cause and not the score."""
    if result.passed:
        return "ok"
    if result.answer == UNKNOWN:
        return "missing: the fact was not in the context"
    if not result.task.expected:
        return "stale: answered from something that should be gone"
    if UNKNOWN in result.answer:
        return "partial: one of two facts was missing"
    return "wrong: another line was believed or a detail was cut"
