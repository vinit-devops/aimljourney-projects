"""A byte-pair tokenizer you can train in a second and read in five minutes.

Training starts with 256 single-byte tokens and repeatedly joins the most common neighbouring
pair. Encoding replays those joins in the order they were learned.
"""

import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

FIXTURES = Path(__file__).parent.parent / "fixtures"
# Joins never cross these chunks, so " parcel" can become a token but "parcel was" cannot.
CHUNK = re.compile(r" ?[^\W\d_]+| ?\d+| ?[^\w\s]+|_+|\s+")
Pair = tuple[int, int]


def join(ids: list[int], pair: Pair, new_id: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < len(ids):
        if i + 1 < len(ids) and (ids[i], ids[i + 1]) == pair:
            out.append(new_id)
            i += 2
        else:
            out.append(ids[i])
            i += 1
    return out


@dataclass(frozen=True)
class Tokenizer:
    merges: tuple[Pair, ...]

    @property
    def vocabulary(self) -> list[bytes]:
        table = [bytes([b]) for b in range(256)]
        for left, right in self.merges:
            table.append(table[left] + table[right])
        return table

    def encode(self, text: str) -> list[int]:
        rank = {pair: i for i, pair in enumerate(self.merges)}
        out: list[int] = []
        for chunk in CHUNK.findall(text):
            ids = list(chunk.encode())
            while len(ids) > 1:
                pair = min(pairwise(ids), key=lambda p: rank.get(p, len(rank)))
                if pair not in rank:
                    break
                ids = join(ids, pair, 256 + rank[pair])
            out.extend(ids)
        return out

    def decode(self, ids: list[int]) -> str:
        """Join bytes first and decode once: one token may hold half of a character."""
        table = self.vocabulary
        return b"".join(table[i] for i in ids).decode(errors="replace")

    def pieces(self, text: str) -> list[str]:
        """Show each token. Bytes that are not whole characters appear as <xx>."""
        table = self.vocabulary
        shown: list[str] = []
        for i in self.encode(text):
            try:
                shown.append(table[i].decode())
            except UnicodeDecodeError:
                shown.append(f"<{table[i].hex()}>")
        return shown


def train(text: str, merges: int) -> Tokenizer:
    """Learn up to `merges` joins. Ties go to the smaller pair so every run agrees."""
    if merges < 0:
        raise ValueError("merges cannot be negative")
    chunks = [(list(c.encode()), n) for c, n in Counter(CHUNK.findall(text)).items()]
    learned: list[Pair] = []
    for new_id in range(256, 256 + merges):
        pairs: Counter[Pair] = Counter()
        for ids, count in chunks:
            for pair in pairwise(ids):
                pairs[pair] += count
        if not pairs:
            break
        best = min(pairs, key=lambda p: (-pairs[p], p))
        if pairs[best] < 2:
            break  # A pair seen once teaches nothing reusable.
        learned.append(best)
        chunks = [(join(ids, best, new_id), n) for ids, n in chunks]
    return Tokenizer(tuple(learned))


def train_on_corpus(merges: int) -> Tokenizer:
    return train((FIXTURES / "corpus.txt").read_text(encoding="utf-8"), merges)
