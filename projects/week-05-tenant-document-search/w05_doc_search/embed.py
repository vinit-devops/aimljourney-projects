"""Hashed embeddings: a repeatable vector made from words and letter groups.

This is not a trained embedding model. It rewards shared spelling, so "invoice" matches
"invoices", and it knows nothing about meaning, so "baby" does not match "birth".
"""

import re
import zlib

import numpy as np
from numpy.typing import NDArray

DIMENSIONS = 256
Vector = NDArray[np.float32]
COMMON = set("a an and are at be by can do each for from how i if in is it may my of on or".split())
COMMON |= set("our that the this to up was we what when who will with you your".split())


def embed(text: str) -> Vector:
    out = np.zeros(DIMENSIONS)
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in COMMON:
            continue
        letters = f"<{word}>"
        parts = [(word, 1.0), *((letters[i : i + 3], 0.3) for i in range(len(letters) - 2))]
        for part, weight in parts:
            h = zlib.crc32(part.encode())
            # A sign bit makes unrelated words that share a column cancel out on average.
            out[h % DIMENSIONS] += weight if h & 0x10000 else -weight
    length = np.linalg.norm(out)
    return (out / length if length else out).astype(np.float32)


def similarities(vectors: NDArray[np.floating], query: Vector) -> NDArray[np.float64]:
    """Cosine similarity for unit vectors, rounded so ties break the same way everywhere."""
    return np.round(vectors.astype(np.float64) @ query.astype(np.float64), 9)
