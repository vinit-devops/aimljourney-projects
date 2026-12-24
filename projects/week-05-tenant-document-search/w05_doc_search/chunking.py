"""Three ways to cut a document. Every chunk remembers where it came from."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    start: int
    end: int
    text: str


def _spans(text: str, spans: Iterator[tuple[int, int]]) -> list[Chunk]:
    return [Chunk(a, b, text[a:b]) for a, b in spans if text[a:b].strip()]


def fixed(text: str, size: int = 160, overlap: int = 40) -> list[Chunk]:
    """Cut every `size` characters. Simple, and happy to cut a rule in half."""
    if not 0 <= overlap < size:
        raise ValueError("overlap must be at least 0 and smaller than size")
    step = size - overlap
    last = max(len(text) - overlap, 1)
    return _spans(text, ((i, min(i + size, len(text))) for i in range(0, last, step)))


def sentences(text: str, size: int = 160) -> list[Chunk]:
    """Pack whole sentences or lines until the next one would not fit."""
    spans: list[tuple[int, int]] = []
    for match in re.finditer(r"[^.\n]*[.\n]+\s*|[^.\n]+$", text):
        start, end = match.span()
        if spans and end - spans[-1][0] <= size:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return _spans(text, iter(spans))


def sections(text: str) -> list[Chunk]:
    """Cut before each heading, so a heading stays with the text it describes."""
    starts = [0, *(m.start() for m in re.finditer(r"^#+ ", text, re.M) if m.start())]
    return _spans(text, zip(starts, [*starts[1:], len(text)], strict=True))


STRATEGIES: dict[str, Callable[[str], list[Chunk]]] = {
    "fixed": fixed,
    "sentences": sentences,
    "sections": sections,
}
