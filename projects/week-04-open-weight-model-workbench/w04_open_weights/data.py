"""Invented support messages in two dialects: customers' plain words and depot jargon."""

import json
import random
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

FIXTURES = Path(__file__).parent.parent / "fixtures"
PHRASES = json.loads((FIXTURES / "phrases.json").read_text(encoding="utf-8"))
LABELS = sorted(PHRASES["plain"])
FEATURES = 1024


@dataclass(frozen=True)
class Dataset:
    texts: list[str]
    labels: NDArray[np.int64]

    @property
    def inputs(self) -> NDArray[np.float64]:
        return featurize(self.texts)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9-]+", text.lower())


def featurize(texts: list[str]) -> NDArray[np.float64]:
    """Hash each word to a column, so there is no vocabulary file and unseen words still fit."""
    out = np.zeros((len(texts), FEATURES))
    for row, text in enumerate(texts):
        for word in words(text):
            out[row, zlib.crc32(word.encode()) % FEATURES] += 1
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1)


def make_messages(dialect: str, count: int, seed: int) -> Dataset:
    """Join a phrase with filler, drop some words, and sometimes mention a second problem."""
    rng = random.Random(f"{dialect}-{seed}")
    texts: list[str] = []
    labels: list[int] = []
    for i in range(count):
        label = LABELS[i % len(LABELS)]
        parts = [rng.choice(PHRASES[dialect][label]), *rng.sample(PHRASES["filler"], 2)]
        if rng.random() < 0.25:
            other = rng.choice(LABELS)
            parts.append("not the same as " + rng.choice(PHRASES[dialect][other]))
        rng.shuffle(parts)
        kept = [w for w in " ".join(parts).split() if rng.random() > 0.2]
        texts.append(" ".join(kept))
        labels.append(LABELS.index(label))
    return Dataset(texts, np.array(labels))


def unseen(data: Dataset, train: Dataset) -> Dataset:
    """Drop messages that also appear in training. Scoring them would reward memory."""
    known = set(train.texts)
    keep = [i for i, text in enumerate(data.texts) if text not in known]
    return Dataset([data.texts[i] for i in keep], data.labels[keep])


def expand_jargon(texts: list[str]) -> list[str]:
    """Look each word up in the glossary and add its plain meaning. It covers only some terms."""
    glossary = PHRASES["glossary"]
    return [t + " " + " ".join(glossary[w] for w in words(t) if w in glossary) for t in texts]
