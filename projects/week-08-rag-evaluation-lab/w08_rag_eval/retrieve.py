"""Two retrieval configurations behind one interface: vectors alone, and vectors plus a graph."""

import re
from collections import defaultdict
from typing import Protocol

import numpy as np

STOP = frozenset(
    "a an and are at be by can do does for from get go how i in is it its much my need of on or "
    "the their there to until up what when where which who will with".split()
)
NAME = re.compile(r"[A-Z][a-zA-Z0-9]*(?: [A-Z][a-zA-Z0-9]*)*")


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9:]+", text.lower()) if w not in STOP]


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


class Retriever(Protocol):
    def scores(self, question: str) -> dict[str, float]:
        """A score in 0..1 for every passage. Higher is better."""
        ...


class VectorRetriever:
    """TF-IDF vectors over words and character trigrams, compared by cosine.

    This stands in for a learned embedding model. Trigrams match "host" with "hosted", but it
    can't know that "car park" and "parking space" mean the same thing.
    """

    def __init__(self, passages: dict[str, str]) -> None:
        self.ids = list(passages)
        features = [self._features(t) for t in passages.values()]
        self.vocabulary = {f: i for i, f in enumerate(sorted({f for fs in features for f in fs}))}
        counts = np.array([self._count(fs) for fs in features])
        self.idf = np.log((1 + len(features)) / (1 + (counts > 0).sum(axis=0))) + 1
        self.matrix = self._normalize(counts * self.idf)

    @staticmethod
    def _features(text: str) -> list[str]:
        found = words(text)
        return found + [f"#{w[i : i + 3]}" for w in found for i in range(len(w) - 2)]

    def _count(self, features: list[str]) -> np.ndarray:
        row = np.zeros(len(self.vocabulary))
        for f in features:
            if f in self.vocabulary:
                row[self.vocabulary[f]] += 1
        return row

    @staticmethod
    def _normalize(m: np.ndarray) -> np.ndarray:
        size = np.linalg.norm(m, axis=-1, keepdims=True)
        return np.divide(m, size, out=np.zeros_like(m), where=size > 0)

    def scores(self, question: str) -> dict[str, float]:
        query = self._normalize(self._count(self._features(question)) * self.idf)
        similarity = self.matrix @ query
        return {i: float(s) for i, s in zip(self.ids, similarity, strict=True)}


class GraphRetriever:
    """Follow shared names from passage to passage, starting at names in the question.

    The graph has two kinds of node, passages and names, with an edge wherever a passage
    mentions a name. A random walk that keeps returning to the question's names gives nearby
    passages a high score, even when they share no words with the question.
    """

    def __init__(
        self, passages: dict[str, str], base: Retriever, graph_weight: float = 0.5, steps: int = 6
    ) -> None:
        self.base, self.graph_weight, self.steps = base, graph_weight, steps
        self.mentions = extract_names(passages)
        self.passages_of: dict[str, list[str]] = defaultdict(list)
        for passage_id, names in self.mentions.items():
            for name in names:
                self.passages_of[name].append(passage_id)

    def linked_names(self, question: str) -> list[str]:
        lowered = question.lower()
        return sorted(n for n in self.passages_of if re.search(rf"\b{n.lower()}\b", lowered))

    def scores(self, question: str) -> dict[str, float]:
        base = self.base.scores(question)
        start = self.linked_names(question)
        if not start or self.graph_weight == 0:
            return base
        walk = self._walk(start)
        top = max(walk.values())
        w = self.graph_weight
        return {i: (1 - w) * s + w * walk.get(i, 0.0) / top for i, s in base.items()}

    def _walk(self, start: list[str], restart: float = 0.3) -> dict[str, float]:
        """Random walk with restart, spread over a fixed number of name-passage-name steps."""
        home = dict.fromkeys(start, 1 / len(start))
        names = dict(home)
        visits: dict[str, float] = defaultdict(float)
        for _ in range(self.steps):
            at_passage: dict[str, float] = defaultdict(float)
            for name, mass in names.items():
                for passage_id in self.passages_of[name]:
                    at_passage[passage_id] += mass / len(self.passages_of[name])
            names = defaultdict(float, {n: restart * m for n, m in home.items()})
            for passage_id, mass in at_passage.items():
                visits[passage_id] += mass
                for name in self.mentions[passage_id]:
                    names[name] += (1 - restart) * mass / len(self.mentions[passage_id])
        return visits


def extract_names(passages: dict[str, str]) -> dict[str, list[str]]:
    """Find capitalised names. Real systems use a language model here, and also make mistakes.

    A capital at the start of a sentence proves nothing, so a one-word name must also appear
    capitalised somewhere in the middle of a sentence.
    """
    middle: set[str] = set()
    anywhere: dict[str, set[str]] = {}
    for passage_id, text in passages.items():
        found: set[str] = set()
        for sentence in sentences(text):
            for match in NAME.finditer(sentence):
                name = match.group().removeprefix("The ")
                if match.start() > 0 or " " in match.group():
                    middle.add(name)
                found.add(name)
        anywhere[passage_id] = found
    return {i: sorted(names & middle) for i, names in anywhere.items()}


def rank(scores: dict[str, float], k: int) -> list[str]:
    return sorted(scores, key=lambda i: (-scores[i], i))[:k]
