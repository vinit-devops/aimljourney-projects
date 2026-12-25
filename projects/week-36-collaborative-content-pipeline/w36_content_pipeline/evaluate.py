"""Count reading errors against the known text."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .media import draw, play, read_audio, read_image

Modality = Literal["image", "audio"]


def distance(truth: Sequence[str], guess: Sequence[str]) -> int:
    """Fewest insertions, deletions and replacements that turn the guess into the truth."""
    row = list(range(len(guess) + 1))
    for i, expected in enumerate(truth, 1):
        previous, row[0] = row[0], i
        for j, actual in enumerate(guess, 1):
            change = previous + (expected != actual)
            previous, row[j] = row[j], min(change, row[j] + 1, row[j - 1] + 1)
    return row[-1]


@dataclass(frozen=True)
class Errors:
    characters: float
    words: float
    numbers: float  # Share of words with a digit that came out wrong. These cost money.


def error_rates(pairs: Sequence[tuple[str, str]]) -> Errors:
    """Add up errors over all texts first, so that a short note doesn't weigh as much as a page."""
    if not any(truth for truth, _ in pairs):
        raise ValueError("error rates need some true text")
    char_errors = sum(distance(t, g) for t, g in pairs)
    word_errors = sum(distance(t.split(), g.split()) for t, g in pairs)
    numbers = wrong = 0
    for truth, guess in pairs:
        left = guess.split()
        for word in (w for w in truth.split() if any(c.isdigit() for c in w)):
            numbers += 1
            if word in left:
                left.remove(word)
            else:
                wrong += 1
    return Errors(
        char_errors / sum(len(t) for t, _ in pairs),
        word_errors / sum(len(t.split()) for t, _ in pairs),
        wrong / max(numbers, 1),
    )


@dataclass(frozen=True)
class Level:
    noise: float
    errors: Errors
    confidence: float


def sweep(texts: list[str], modality: Modality, levels: list[float], copies: int) -> list[Level]:
    """Write every text several times with fresh noise, read it back and count."""
    write, read = (draw, read_image) if modality == "image" else (play, read_audio)
    rows = []
    for noise in levels:
        pairs, sure = [], []
        for number, text in enumerate(texts * copies):
            reading = read(write(text, noise, seed=number))
            pairs.append((text, reading.text))
            sure.append(reading.confidence)
        rows.append(Level(noise, error_rates(pairs), sum(sure) / len(sure)))
    return rows
