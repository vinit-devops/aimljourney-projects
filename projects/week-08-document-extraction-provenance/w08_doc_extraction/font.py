"""A 5 by 7 dot font. The sample maker draws with it and the reader matches against it.

Using one font on both sides makes this a small, fair test of noise and nothing else. Real scans
have many fonts, sizes, angles and handwriting, which is why real OCR uses trained models.
"""

import numpy as np

COLUMNS, ROWS = 5, 7
PITCH, LEADING = 6, 11  # dots from one character, or one line, to the next

# Seven rows for each character. Each row is five bits, leftmost dot first.
_ROWS = {
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0E11101010110E", "D": "1C12111111121C",
    "E": "1F10101E10101F", "F": "1F10101E101010", "G": "0E11101711110F", "H": "1111111F111111",
    "I": "0E04040404040E", "J": "0702020202120C", "K": "11121418141211", "L": "1010101010101F",
    "M": "111B1515111111", "N": "11111915131111", "O": "0E11111111110E", "P": "1E11111E101010",
    "Q": "0E11111115120D", "R": "1E11111E141211", "S": "0F10100E01011E", "T": "1F040404040404",
    "U": "1111111111110E", "V": "11111111110A04", "W": "1111111515150A", "X": "11110A040A1111",
    "Y": "1111110A040404", "Z": "1F01020408101F", "0": "0E11131519110E", "1": "040C040404040E",
    "2": "0E11010204081F", "3": "1F02040201110E", "4": "02060A121F0202", "5": "1F101E0101110E",
    "6": "0608101E11110E", "7": "1F010204080808", "8": "0E11110E11110E", "9": "0E11110F01020C",
    ":": "000C0C000C0C00", "-": "0000001F000000", ".": "00000000000C0C", "/": "00010204081000",
    " ": "00000000000000",
}  # fmt: skip


def _dots(code: str) -> np.ndarray:
    rows = [int(code[i : i + 2], 16) for i in range(0, 14, 2)]
    return np.array([[(row >> (4 - bit)) & 1 for bit in range(COLUMNS)] for row in rows], float)


GLYPHS = {char: _dots(code) for char, code in _ROWS.items()}
CHARACTERS = "".join(GLYPHS)
TEMPLATES = np.stack([GLYPHS[c].ravel() for c in CHARACTERS])


def draw(lines: list[str], scale: int = 3, margin: int = 12) -> np.ndarray:
    """Draw lines of text as an 8-bit grey picture: 255 is paper, 0 is ink."""
    width = max(len(line) for line in lines) * PITCH * scale + 2 * margin
    height = len(lines) * LEADING * scale + 2 * margin
    picture = np.full((height, width), 255, np.uint8)
    for row, line in enumerate(lines):
        for column, char in enumerate(line):
            y, x = margin + row * LEADING * scale, margin + column * PITCH * scale
            dots = np.kron(GLYPHS[char], np.ones((scale, scale)))
            picture[y : y + ROWS * scale, x : x + COLUMNS * scale][dots > 0] = 0
    return picture
