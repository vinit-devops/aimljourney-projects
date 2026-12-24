"""Three ways to fill the same window. Rules and question always go in first."""

from collections.abc import Sequence
from typing import Literal, get_args

from .budget import ContextWindow
from .compact import compact
from .contracts import Item, Strict, Task, Turn
from .memory import MemoryStore

Strategy = Literal["full", "compacted", "memory"]
STRATEGIES: tuple[Strategy, ...] = get_args(Strategy)
RULES = "Answer only from the context. Say you don't know when it is not there. Cite the source."


class Settings(Strict):
    window: int = 2200
    reply_reserve: int = 200
    keep_last: int = 8
    """Newest turns the compacted strategy keeps word for word."""
    summary_words: int = 12
    short_term: int = 4
    """Newest turns the memory strategy keeps word for word."""
    top_k: int = 3
    today: int = 30
    tenant_filter: bool = True


def as_item(turn: Turn) -> Item:
    return Item(source="turn", ref=turn.id, tenant=turn.tenant, text=turn.text)


def add_recent(window: ContextWindow, turns: Sequence[Turn]) -> None:
    """Newest first until the budget runs out, then restore reading order."""
    with window.section("recent") as recent:
        for index, turn in enumerate(reversed(turns)):
            if not recent.offer(as_item(turn)):
                # Stop at the first miss: a gap in the middle of a conversation misleads.
                recent.dropped.extend(t.id for t in turns[: len(turns) - index - 1])
                break
        recent.items.reverse()


def build(
    strategy: Strategy, task: Task, turns: Sequence[Turn], store: MemoryStore, settings: Settings
) -> ContextWindow:
    own = [t for t in turns if t.tenant == task.tenant]
    with ContextWindow(settings.window, settings.reply_reserve) as window:
        with window.section("rules") as rules:
            rules.require(Item(source="rules", ref="app", tenant=task.tenant, text=RULES))
            rules.require(
                Item(source="question", ref=task.id, tenant=task.tenant, text=task.question)
            )
        match strategy:
            case "full":
                add_recent(window, own)
            case "compacted":
                split = max(len(own) - settings.keep_last, 0)
                with window.section("summary") as summary:
                    for item in compact(own[:split], settings.summary_words):
                        summary.offer(item)
                add_recent(window, own[split:])
            case "memory":
                found = store.search(
                    task.tenant,
                    task.question,
                    settings.today,
                    settings.top_k,
                    unsafe_all_tenants=not settings.tenant_filter,
                )
                with window.section("memories") as memories:
                    for item in found:
                        memories.offer(item)
                add_recent(window, own[max(len(own) - settings.short_term, 0) :])
    return window
