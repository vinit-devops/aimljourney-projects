"""Run a page's drawing instructions and return words, each with a box on the page.

Coordinates are PDF points: 72 to an inch, measured from the bottom-left corner.
"""

from dataclasses import dataclass
from itertools import groupby
from typing import Any, Literal

import numpy as np

from .ocr import read_picture
from .pdf import Lexer, Operator, Pdf, PdfError, Stream

MAX_PIXELS = 3_000_000
MAX_PICTURES = 5  # on one page, because drawing the same picture again costs a full read
MAX_OPERATORS = 20_000
Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)
ADVANCE = 0.6  # every Courier character is 600/1000 of the font size wide


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    def join(self, other: "Box") -> "Box":
        return Box(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )

    def contains_middle_of(self, other: "Box") -> bool:
        x, y = (other.x0 + other.x1) / 2, (other.y0 + other.y1) / 2
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def __str__(self) -> str:
        return ",".join(f"{v:.0f}" for v in (self.x0, self.y0, self.x1, self.y1))


@dataclass(frozen=True)
class Word:
    text: str
    page: int
    line: int
    box: Box
    confidence: float
    method: Literal["text", "ocr"]


def multiply(a: Matrix, b: Matrix) -> Matrix:
    """Apply a first, then b."""
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


def place(box: Box, m: Matrix) -> Box:
    if m[1] or m[2]:
        raise PdfError("rotated or slanted content is not supported")
    xs = sorted((box.x0 * m[0] + m[4], box.x1 * m[0] + m[4]))
    ys = sorted((box.y0 * m[3] + m[5], box.y1 * m[3] + m[5]))
    return Box(xs[0], ys[0], xs[1], ys[1])


class PageReader:
    def __init__(self, pdf: Pdf, page: dict[str, Any], number: int) -> None:
        self.pdf, self.number = pdf, number
        self.resources = pdf.get(page.get("Resources"))
        contents = pdf.get(page.get("Contents"))
        if not isinstance(contents, Stream):
            raise PdfError(f"page {number} has no single content stream")
        self.content = pdf.decode(contents)
        self.characters: list[tuple[str, Box]] = []
        self.words: list[Word] = []
        self.matrix, self.saved = IDENTITY, list[Matrix]()
        self.line_start, self.text_matrix = IDENTITY, IDENTITY
        self.size, self.leading = 0.0, 0.0
        self.pictures = 0

    def read(self) -> list[Word]:
        lexer, operands = Lexer(self.content), list[Any]()
        for _ in range(MAX_OPERATORS):
            lexer.skip_space()
            if lexer.position >= len(self.content):
                return self._words_from_characters() + self.words
            value = lexer.value()
            if not isinstance(value, Operator):
                operands.append(value)
                continue
            try:
                self._run(value.name, operands)
            except (TypeError, ValueError, IndexError) as exc:
                if isinstance(exc, PdfError):
                    raise
                raise PdfError(f"operator {value.name} has the wrong operands") from exc
            operands = []
        raise PdfError(f"page {self.number} has too many instructions")

    def _run(self, name: str, args: list[Any]) -> None:
        match name:
            case "q":
                self.saved.append(self.matrix)
            case "Q":
                self.matrix = self.saved.pop()
            case "cm":
                self.matrix = multiply(_matrix(args), self.matrix)
            case "BT":
                self.line_start = self.text_matrix = IDENTITY
            case "Tf":
                self._check_font(args[0])
                self.size = float(args[1])
            case "TL":
                self.leading = float(args[0])
            case "Td":
                self._move(float(args[0]), float(args[1]))
            case "T*":
                self._move(0, -self.leading)
            case "Tm":
                self.line_start = self.text_matrix = _matrix(args)
            case "Tj":
                self._show(args[0])
            case "TJ":
                for piece in args[0]:
                    if isinstance(piece, str):
                        self._show(piece)
                    else:  # thousandths of the font size, and positive means move left
                        self._advance(-float(piece) / 1000 * self.size)
            case "Do":
                self._picture(args[0])
            case _:
                pass  # colours, lines and other drawing don't change the text

    def _resource(self, kind: str, name: str) -> Any:  # noqa: ANN401
        """Look up a font or picture. Any step can be missing or the wrong type."""
        group = self.pdf.get(self.resources.get(kind)) if isinstance(self.resources, dict) else None
        return self.pdf.get(group.get(name)) if isinstance(group, dict) else None

    def _check_font(self, name: str) -> None:
        font = self._resource("Font", name)
        if not isinstance(font, dict) or font.get("BaseFont") != "Courier":
            raise PdfError("only the Courier font is supported, other widths are unknown")

    def _move(self, x: float, y: float) -> None:
        self.line_start = self.text_matrix = multiply((1, 0, 0, 1, x, y), self.line_start)

    def _advance(self, x: float) -> None:
        self.text_matrix = multiply((1, 0, 0, 1, x, 0), self.text_matrix)

    def _show(self, text: str) -> None:
        for char in text:
            width = ADVANCE * self.size
            box = Box(0, -0.2 * self.size, width, 0.8 * self.size)
            where = place(box, multiply(self.text_matrix, self.matrix))
            self.characters.append((char, where))
            self._advance(width)

    def _words_from_characters(self) -> list[Word]:
        """Group by height on the page, then split at spaces. Stream order is not trusted."""
        words: list[Word] = []
        ordered = sorted(self.characters, key=lambda c: (-round(c[1].y0), c[1].x0))
        for line, (_, group) in enumerate(groupby(ordered, key=lambda c: round(c[1].y0))):
            for is_space, letters in groupby(group, key=lambda c: c[0].isspace()):
                if not is_space:
                    run = list(letters)
                    box = run[0][1].join(run[-1][1])
                    text = "".join(c for c, _ in run)
                    words.append(Word(text, self.number, line, box, 1.0, "text"))
        return words

    def _picture(self, name: str) -> None:
        self.pictures += 1
        if self.pictures > MAX_PICTURES:
            raise PdfError(f"more than {MAX_PICTURES} pictures on one page")
        image = self._resource("XObject", name)
        if not isinstance(image, Stream) or image.entries.get("Subtype") != "Image":
            raise PdfError(f"picture {name} is missing")
        width, height = image.entries.get("Width"), image.entries.get("Height")
        if not isinstance(width, int) or not isinstance(height, int) or min(width, height) < 1:
            raise PdfError("the picture has no usable size")
        if width * height > MAX_PIXELS:  # checked before any pixel is decompressed
            raise PdfError(f"the picture has more than {MAX_PIXELS} pixels")
        if (
            image.entries.get("ColorSpace") != "DeviceGray"
            or image.entries.get("BitsPerComponent") != 8
        ):
            raise PdfError("only 8-bit grey pictures are supported")
        pixels = self.pdf.decode(image)
        if len(pixels) != width * height:
            raise PdfError("the picture data doesn't match its stated size")
        picture = np.frombuffer(pixels, np.uint8).reshape(height, width)
        for read in read_picture(picture):
            # A picture fills the unit square, with its first row at the top.
            x0, top, x1, bottom = read.pixels
            unit = Box(x0 / width, 1 - bottom / height, x1 / width, 1 - top / height)
            box = place(unit, self.matrix)
            self.words.append(Word(read.text, self.number, read.line, box, read.confidence, "ocr"))


def _matrix(args: list[Any]) -> Matrix:
    a, b, c, d, e, f = (float(v) for v in args)
    return a, b, c, d, e, f


def read_document(data: bytes) -> list[Word]:
    pdf = Pdf(data)
    return [w for n, page in enumerate(pdf.pages(), 1) for w in PageReader(pdf, page, n).read()]
