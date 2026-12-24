"""Choose which retrieved chunks go into the prompt when space is limited."""

from collections.abc import Sequence
from dataclasses import dataclass

from .corpus import Chunk, words


def token_estimate(text: str) -> int:
    """About 4 characters a token in English. Use the model's own tokenizer for real limits."""
    return -(-len(text) // 4)


@dataclass(frozen=True)
class Packed:
    chunks: list[Chunk]
    text: str
    tokens: int


def pack(ranked: Sequence[Chunk], budget: int, max_overlap: float = 0.8) -> Packed:
    """Take chunks in rank order, skip near-copies, and skip any chunk that does not fit."""
    chosen: list[Chunk] = []
    lines: list[str] = []
    seen: list[set[str]] = []
    for chunk in ranked:
        # The label lets the answer cite its source, so its tokens count too.
        line = f"[{chunk.id}] {chunk.context} {chunk.text}"
        unique = set(words(f"{chunk.context} {chunk.text}"))
        copied = any(len(unique & s) / max(len(unique | s), 1) > max_overlap for s in seen)
        if copied or token_estimate("\n".join([*lines, line])) > budget:
            continue
        chosen.append(chunk)
        lines.append(line)
        seen.append(unique)
    text = "\n".join(lines)
    return Packed(chosen, text, token_estimate(text))
