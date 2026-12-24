"""Turn a model's raw scores (logits) into one chosen token."""

from collections import Counter
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]

# Hand-written scores for the word after "Your parcel is". No model produced these.
EXAMPLE_LOGITS = {
    "delayed": 3.2, "ready": 2.9, "here": 2.1, "lost": 1.4,
    "heavy": 0.2, "purple": -1.5, "singing": -2.6,
}  # fmt: skip


def softmax(scores: Array) -> Array:
    shifted = np.exp(scores - scores.max(axis=-1, keepdims=True))
    return shifted / shifted.sum(axis=-1, keepdims=True)


def probabilities(logits: Sequence[float], temperature: float, top_p: float) -> Array:
    """Apply temperature, then keep the smallest group of tokens holding `top_p` of the mass."""
    if temperature < 0:
        raise ValueError("temperature cannot be negative")
    if not 0 < top_p <= 1:
        raise ValueError("top_p must be above 0 and at most 1")
    scores = np.asarray(logits, dtype=np.float64)
    if temperature == 0:
        # Dividing by zero is undefined, so zero is defined as "always take the top score".
        return np.eye(len(scores))[int(np.argmax(scores))]
    p = softmax(scores / temperature)
    order = np.argsort(-p, kind="stable")
    # Mass *before* each token: the token that crosses the line stays, so one always survives.
    before = np.cumsum(p[order]) - p[order]
    p[order[before >= top_p]] = 0
    return p / p.sum()


def draw(names: list[str], p: Array, draws: int, seed: int) -> Counter[str]:
    rng = np.random.default_rng(seed)
    return Counter([names[int(i)] for i in rng.choice(len(p), size=draws, p=p)])
