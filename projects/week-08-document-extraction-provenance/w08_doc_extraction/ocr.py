"""Optical character recognition by comparing dots with known letter shapes.

Each step is real: find the lines, find where the characters start, average each dot, pick the
closest letter. The confidence says how clearly the best letter beat the second best.
"""

from dataclasses import dataclass

import numpy as np

from .font import CHARACTERS, COLUMNS, PITCH, ROWS, TEMPLATES

DISTANCE = np.abs(TEMPLATES[:, None] - TEMPLATES[None]).sum(axis=2)


@dataclass(frozen=True)
class ReadWord:
    text: str
    line: int
    pixels: tuple[int, int, int, int]  # left, top, right, bottom
    confidence: float  # of its least certain character


def read_picture(picture: np.ndarray, scale: int = 3) -> list[ReadWord]:
    ink = normalize(picture)
    words: list[ReadWord] = []
    for line, top in enumerate(find_lines(ink, scale)):
        left, letters, confidence = _read_line(ink[top : top + ROWS * scale], scale)
        start = 0
        for text in letters.split(" "):
            if text:
                x = left + start * PITCH * scale
                right = x + (len(text) * PITCH - 1) * scale
                least = float(confidence[start : start + len(text)].min())
                words.append(ReadWord(text, line, (x, top, right, top + ROWS * scale), least))
            start += len(text) + 1
    return words


def normalize(picture: np.ndarray) -> np.ndarray:
    """0 for paper and 1 for ink, whatever the overall brightness of the scan."""
    dark, light = np.percentile(picture, [1, 90])
    if light - dark < 20:
        return np.zeros(picture.shape)  # an empty or unreadable page
    return np.clip((light - picture) / (light - dark), 0, 1)


def find_lines(ink: np.ndarray, scale: int) -> list[int]:
    """Top row of each text line: the darkest bands, taken greedily without overlap."""
    height = ROWS * scale
    rows = ink.mean(axis=1)
    if len(rows) < height or rows.max() == 0:
        return []
    bands = np.convolve(rows, np.ones(height) / height, mode="valid")
    paper = float(np.percentile(rows, 10))
    enough = paper + 0.25 * (float(bands.max()) - paper)
    tops: list[int] = []
    for top in np.argsort(-bands, kind="stable"):
        if bands[top] <= enough:
            break
        if all(abs(top - other) >= height for other in tops):
            tops.append(int(top))
    return sorted(tops)


def _read_line(band: np.ndarray, scale: int) -> tuple[int, str, np.ndarray]:
    """Try each possible start column and keep the one where the letters fit best."""
    pitch = PITCH * scale
    count = (band.shape[1] - pitch) // pitch
    best: tuple[float, int, np.ndarray] | None = None
    for left in range(pitch):
        cells = np.stack([_dots(band, left + n * pitch, scale) for n in range(count)])
        distance = np.abs(cells[:, None] - TEMPLATES[None]).sum(axis=2)
        total = float(distance.min(axis=1).sum())
        if best is None or total < best[0]:
            best = (total, left, distance)
    if best is None:
        return 0, "", np.zeros(0)
    _, left, distance = best
    order = np.argsort(distance, axis=1, kind="stable")
    rows = np.arange(count)
    first, second = order[:, 0], order[:, 1]
    # On a clean scan the gap equals the distance between the two letter shapes, giving 1.
    gap = distance[rows, second] - distance[rows, first]
    confidence = np.clip(gap / DISTANCE[first, second], 0, 1)
    return left, "".join(CHARACTERS[i] for i in first), confidence


def _dots(band: np.ndarray, x: int, scale: int) -> np.ndarray:
    """Average each dot over its pixels. This is what lets the reader survive some noise."""
    cell = band[:, x : x + COLUMNS * scale]
    return cell.reshape(ROWS, scale, COLUMNS, scale).mean(axis=(1, 3)).ravel()
