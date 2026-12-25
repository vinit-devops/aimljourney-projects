"""Read pixels: straighten the page, find the character grid, match every cell to the font.

This is a small optical character reader standing in for a vision model. It is real code that
makes real mistakes, but it only knows one font at one size.
"""

from dataclasses import dataclass
from math import ceil

import numpy as np

from .contracts import Gray
from .font import CELL_WIDTH, GLYPH_HEIGHT, GLYPHS, ROW_PITCH
from .render import rotate

PATCH = 28
BLANK_BELOW = 0.34  # correlation under this means "no character here"
_NAMES = "".join(GLYPHS)


def _normalise(patches: np.ndarray) -> np.ndarray:
    centred = patches - patches.mean(axis=-1, keepdims=True)
    length = np.linalg.norm(centred, axis=-1, keepdims=True)
    return centred / np.where(length < 1e-9, 1.0, length)


_TEMPLATES = _normalise(np.array([g.ravel() for g in GLYPHS.values()]))
_likeness = _TEMPLATES @ _TEMPLATES.T
np.fill_diagonal(_likeness, -1.0)
# How far each letter is from its nearest lookalike on a perfect page.
_CLEAN_GAP = 1.0 - _likeness.max(axis=1)


@dataclass(frozen=True)
class Grid:
    """Recognised characters by row and column, with a confidence for each."""

    rows: tuple[str, ...]
    confidence: np.ndarray
    skew_degrees: float


def image_tokens(page: Gray) -> int:
    """One token per 28 by 28 patch. Vendors differ; this is a planning rule."""
    height, width = page.shape
    return ceil(width / PATCH) * ceil(height / PATCH)


def find_skew(page: Gray, limit: float = 5.0) -> float:
    """Text rows make sharp stripes when the page is straight. Search for the sharpest."""
    y, x = np.nonzero(page > 0.5)
    if len(y) == 0:
        return 0.0
    step = max(1, len(y) // 20_000)
    y, x = y[::step], x[::step]

    def sharpness(degrees: float) -> float:
        angle = np.deg2rad(degrees)
        rows = np.round(y * np.cos(angle) + x * np.sin(angle)).astype(int)
        counts = np.bincount(rows - rows.min())
        return float((counts.astype(np.float64) ** 2).sum())

    coarse = max(np.arange(-limit, limit + 0.01, 0.5), key=sharpness)
    fine = max(np.arange(coarse - 0.5, coarse + 0.51, 0.05), key=sharpness)
    return round(float(fine), 2)


def _phase(profile: np.ndarray, pitch: int, gap: int) -> int:
    """Fold a profile by the character pitch and find where the empty gap falls."""
    folded = np.array([profile[start::pitch].mean() for start in range(pitch)])
    ink_in_gap = [sum(folded[(p - 1 - g) % pitch] for g in range(gap)) for p in range(pitch)]
    return int(np.argmin(ink_in_gap))


def _score(page: Gray, top: int, left: int) -> np.ndarray:
    glyph_width = CELL_WIDTH - 3
    rows = (page.shape[0] - top - GLYPH_HEIGHT) // ROW_PITCH + 1
    columns = (page.shape[1] - left - glyph_width) // CELL_WIDTH + 1
    patches = np.array(
        [
            page[y : y + GLYPH_HEIGHT, x : x + glyph_width].ravel()
            for y in range(top, top + rows * ROW_PITCH, ROW_PITCH)
            for x in range(left, left + columns * CELL_WIDTH, CELL_WIDTH)
        ]
    )
    return (_normalise(patches) @ _TEMPLATES.T).reshape(rows, columns, -1)


def read_grid(page: Gray) -> Grid:
    skew = find_skew(page)
    straight = rotate(page, -skew) if skew else page
    top = _phase(straight.sum(axis=1), ROW_PITCH, ROW_PITCH - GLYPH_HEIGHT)
    left = _phase(straight.sum(axis=0), CELL_WIDTH, 3)
    # Straightening leaves the grid off by up to a pixel, so try the neighbours too.
    options = [
        _score(straight, y, x)
        for y in range(max(0, top - 1), top + 2)
        for x in range(max(0, left - 1), left + 2)
    ]
    scores = max(options, key=lambda s: float(np.sum(np.square(np.clip(s.max(axis=2), 0, 1)))))
    order = np.sort(scores, axis=2)
    winner = scores.argmax(axis=2)
    blank = order[..., -1] < BLANK_BELOW
    # Confidence is the lead over the runner-up, as a share of the lead on a perfect page.
    lead = np.clip((order[..., -1] - order[..., -2]) / _CLEAN_GAP[winner], 0, 1)
    rows = tuple(
        "".join(" " if blank[r, c] else _NAMES[winner[r, c]] for c in range(winner.shape[1]))
        for r in range(winner.shape[0])
    )
    return Grid(rows, np.where(blank, 1.0, lead), skew)
