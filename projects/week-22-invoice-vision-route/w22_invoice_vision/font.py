"""A 5 by 7 bitmap font. The renderer draws with it and the reader matches against it."""

import numpy as np

from .contracts import Gray

# Five column bytes per character, lowest bit at the top.
_COLUMNS = """
0 3E5149453E|1 00427F4000|2 4261514946|3 2141454B31|4 1814127F10|5 2745454539|6 3C4A494930
7 0171090503|8 3649494936|9 064949291E|A 7E1111117E|B 7F49494936|C 3E41414122|D 7F4141221C
E 7F49494941|F 7F09090901|G 3E4149497A|H 7F0808087F|I 00417F4100|J 2040413F01|K 7F08142241
L 7F40404040|M 7F020C027F|N 7F0408107F|O 3E4141413E|P 7F09090906|Q 3E4151215E|R 7F09192946
S 4649494931|T 01017F0101|U 3F4040403F|V 1F2040201F|W 3F4038403F|X 6314081463|Y 0708700807
Z 6151494543|. 0060600000|- 0808080808|/ 2010080402|: 0036360000
"""
SCALE = 3  # pixels per font dot
CELL_WIDTH = 6 * SCALE  # five dots and one dot of space
GLYPH_HEIGHT = 7 * SCALE
ROW_PITCH = 10 * SCALE  # seven dots and three dots of space
MARGIN = 24


def _glyph(code: str) -> Gray:
    columns = bytes.fromhex(code)
    dots = np.array([[(c >> row) & 1 for c in columns] for row in range(7)], dtype=np.float64)
    return np.kron(dots, np.ones((SCALE, SCALE))).astype(np.float64)


GLYPHS: dict[str, Gray] = {
    name: _glyph(code)
    for name, code in (
        entry.split(" ") for entry in _COLUMNS.replace("\n", "|").split("|") if entry
    )
}
