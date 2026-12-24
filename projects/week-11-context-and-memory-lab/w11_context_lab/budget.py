"""A context window with an enforced token budget, written as nested context managers.

    with ContextWindow(limit=1200, reply_reserve=200) as window:
        with window.section("rules") as rules:
            rules.require(item)          # raises if it does not fit
        with window.section("history", cap=600) as history:
            history.offer(other_item)    # returns False if it does not fit

A section is all or nothing: if its block raises, the window forgets everything it added.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Self

from .contracts import Item, count_tokens


class BudgetExceeded(ValueError):
    """Something that must be in the request does not fit."""


class Section:
    def __init__(self, name: str, allowance: int) -> None:
        self.name = name
        self.allowance = allowance
        self.used = 0
        self.items: list[Item] = []
        self.dropped: list[str] = []

    def offer(self, item: Item) -> bool:
        cost = count_tokens(item.render())
        if self.used + cost > self.allowance:
            self.dropped.append(item.ref)
            return False
        self.items.append(item)
        self.used += cost
        return True

    def require(self, item: Item) -> None:
        if not self.offer(item):
            raise BudgetExceeded(f"{self.name}: required item {item.ref} does not fit")


class ContextWindow:
    def __init__(self, limit: int, reply_reserve: int) -> None:
        if reply_reserve < 1 or limit <= reply_reserve:
            raise ValueError("the limit must leave room for both a prompt and a reply")
        self.limit = limit
        self.reply_reserve = reply_reserve
        self.sections: list[Section] = []
        self._open = False
        self._active: Section | None = None

    def __enter__(self) -> Self:
        self._open = True
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self._open = False  # After this the request is frozen: what was counted is what is sent.

    @property
    def used(self) -> int:
        return sum(s.used for s in self.sections)

    @property
    def remaining(self) -> int:
        return self.limit - self.reply_reserve - self.used

    @property
    def items(self) -> list[Item]:
        return [item for s in self.sections for item in s.items]

    @contextmanager
    def section(self, name: str, cap: int | None = None) -> Iterator[Section]:
        if not self._open:
            raise RuntimeError("the context window is closed")
        if self._active:
            raise RuntimeError(f"section {self._active.name} is still open")
        allowance = self.remaining if cap is None else min(cap, self.remaining)
        section = self._active = Section(name, allowance)
        try:
            yield section
        finally:
            self._active = None
        # Reached only on success. Unused allowance flows back because only `used` is counted.
        self.sections.append(section)

    def render(self) -> str:
        return "\n".join(item.render() for item in self.items)
