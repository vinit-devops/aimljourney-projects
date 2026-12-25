"""Generate invoices as pixels plus an optional text layer, then damage them on purpose."""

import random
from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np

from .contracts import Case, Gray, LineItem, money
from .font import CELL_WIDTH, GLYPH_HEIGHT, GLYPHS, MARGIN, ROW_PITCH

VENDORS = ("NORTHWIND PAPER", "HARBOUR TOOLS", "MAPLE CATERING", "OAKFIELD PRINT")
ITEMS = ("DESK LAMP", "PAPER BOX", "TONER SET", "CABLE KIT", "SHELF UNIT", "LUNCH TRAY")
TAX_PERCENT = 8
COLUMNS = 38


@dataclass(frozen=True)
class Invoice:
    vendor: str
    number: str
    date: str
    lines: tuple[LineItem, ...]
    subtotal: int
    tax: int
    total: int

    def truth(self) -> dict[str, str]:
        amounts = {"subtotal": self.subtotal, "tax": self.tax, "total": self.total}
        header = {"vendor": self.vendor, "number": self.number, "date": self.date}
        return header | {name: money(value) for name, value in amounts.items()}


@dataclass(frozen=True)
class Document:
    """What a program receives: pixels (0 white, 1 ink) and perhaps some embedded text."""

    id: str
    pixels: Gray
    text_layer: str | None


@dataclass(frozen=True)
class Span:
    column: int
    row: int
    text: str


def make_invoice(seed: int, large: bool) -> Invoice:
    rng = random.Random(seed)
    lines: list[LineItem] = []
    for item in rng.sample(ITEMS, rng.randint(2, 4)):
        quantity = rng.randint(2, 9)
        unit = rng.randint(200, 900) * (100 if large else 5)
        lines.append(
            LineItem(
                description=item,
                quantity=quantity,
                unit_cents=unit,
                amount_cents=quantity * unit,
            )
        )
    number = f"INV-{rng.randint(1000, 9999)}"
    date = f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
    return totalled(Invoice(rng.choice(VENDORS), number, date, tuple(lines), 0, 0, 0))


def totalled(invoice: Invoice) -> Invoice:
    subtotal = sum(line.amount_cents for line in invoice.lines)
    tax = (subtotal * TAX_PERCENT + 50) // 100
    return replace(invoice, subtotal=subtotal, tax=tax, total=subtotal + tax)


def inflate(invoice: Invoice) -> Invoice:
    """Raise one line and every number that depends on it, so the arithmetic still works."""
    first = invoice.lines[0]
    unit = first.unit_cents + (50_00 if invoice.total >= 500_00 else 5_00)
    raised = first.model_copy(
        update={"unit_cents": unit, "amount_cents": unit * first.quantity},
    )
    return totalled(replace(invoice, lines=(raised, *invoice.lines[1:])))


def lay_out(invoice: Invoice, layout: str) -> list[Span]:
    """Return text spans in the order a file would store them, which may not be reading order."""
    amounts = [
        ("SUBTOTAL", money(invoice.subtotal)),
        ("TAX", money(invoice.tax)),
        ("TOTAL", money(invoice.total)),
    ]
    end = 8 + len(invoice.lines)
    spans = [Span(0, 0, invoice.vendor)]
    if layout == "rows":
        spans += [Span(0, 2, "INVOICE NO:"), Span(12, 2, invoice.number)]
        spans += [Span(0, 3, "DATE:"), Span(12, 3, invoice.date)]
        spans += [
            Span(0, 6, "ITEM"),
            Span(14, 6, "QTY"),
            Span(20, 6, "UNIT"),
            Span(30, 6, "AMOUNT"),
        ]
        for row, line in enumerate(invoice.lines, start=7):
            spans += [Span(0, row, line.description), Span(14, row, str(line.quantity))]
            spans += [
                Span(20, row, money(line.unit_cents)),
                Span(30, row, money(line.amount_cents)),
            ]
        for row, (label, value) in enumerate(amounts, start=end):
            spans += [Span(18, row, label), Span(30, row, value)]
        return spans
    # Values sit under their labels, and the file stores one whole column after another.
    spans += [Span(0, 2, "INVOICE NO"), Span(20, 2, "DATE")]
    spans += [Span(0, 3, invoice.number), Span(20, 3, invoice.date)]
    table = {
        0: ("QTY", [str(line.quantity) for line in invoice.lines]),
        6: ("ITEM", [line.description for line in invoice.lines]),
        19: ("AMOUNT", [money(line.amount_cents) for line in invoice.lines]),
        29: ("UNIT", [money(line.unit_cents) for line in invoice.lines]),
    }
    for column, (heading, values) in table.items():
        spans += [Span(column, 6 + i, text) for i, text in enumerate([heading, *values])]
    spans += [Span(0, end + i, label) for i, (label, _) in enumerate(amounts)]
    return spans + [Span(19, end + i, value) for i, (_, value) in enumerate(amounts)]


def draw(spans: list[Span]) -> Gray:
    rows = max(span.row for span in spans) + 1
    page = np.zeros((rows * ROW_PITCH + 2 * MARGIN, COLUMNS * CELL_WIDTH + 2 * MARGIN))
    for span in spans:
        top = MARGIN + span.row * ROW_PITCH
        for index, character in enumerate(span.text):
            if character == " ":
                continue
            left = MARGIN + (span.column + index) * CELL_WIDTH
            glyph = GLYPHS[character]
            page[top : top + GLYPH_HEIGHT, left : left + glyph.shape[1]] = glyph
    return page


def stored_text(spans: list[Span]) -> str:
    """Join spans as a plain extractor does: a new line whenever the row changes."""
    text = spans[0].text
    for before, span in pairwise(spans):
        text += ("  " if span.row == before.row else "\n") + span.text
    return text


def rotate(page: Gray, degrees: float) -> Gray:
    """Rotate about the centre with bilinear sampling. White fills the corners."""
    height, width = page.shape
    angle = np.deg2rad(degrees)
    y, x = np.mgrid[0:height, 0:width].astype(np.float64)
    y -= (height - 1) / 2
    x -= (width - 1) / 2
    source_x = np.cos(angle) * x - np.sin(angle) * y + (width - 1) / 2
    source_y = np.sin(angle) * x + np.cos(angle) * y + (height - 1) / 2
    left, top = np.floor(source_x).astype(int), np.floor(source_y).astype(int)
    fx, fy = source_x - left, source_y - top
    padded = np.pad(page, 1)

    def at(row: np.ndarray, column: np.ndarray) -> Gray:
        return padded[np.clip(row + 1, 0, height + 1), np.clip(column + 1, 0, width + 1)]

    upper = at(top, left) * (1 - fx) + at(top, left + 1) * fx
    lower = at(top + 1, left) * (1 - fx) + at(top + 1, left + 1) * fx
    return upper * (1 - fy) + lower * fy


def add_noise(page: Gray, share: float, seed: int) -> Gray:
    """Flip this share of pixels, like a dirty scanner glass."""
    flips = np.random.default_rng(seed).random(page.shape) < share
    return np.where(flips, 1 - page, page)


def build(case: Case) -> tuple[Document, Invoice]:
    """Return the document and the invoice the vendor really issued."""
    issued = make_invoice(case.seed, case.large)
    shown = issued
    if case.condition == "tampered_total":
        shown = replace(issued, total=issued.total + 100_00)
    elif case.condition == "tampered_everything":
        shown = inflate(issued)
    spans = lay_out(shown, case.layout)
    pixels, text = draw(spans), stored_text(spans)
    match case.condition:
        case "rotated":
            pixels = rotate(pixels, case.level)
        case "noisy":
            pixels = add_noise(pixels, case.level, case.seed)
        case "smudged":
            total = next(s for s in reversed(spans) if s.text == money(shown.total))
            top, left = MARGIN + total.row * ROW_PITCH, MARGIN + total.column * CELL_WIDTH
            pixels[top + 2 : top + 12, left : left + CELL_WIDTH] = 1.0
        case "unmapped_font":  # the file has no character map, so copies come out as private codes
            text = "".join(c if c.isspace() else chr(0xE000 + ord(c)) for c in text)
        case "swapped_digits":  # the character map is wrong, and nothing looks odd
            text = text.translate(str.maketrans("38", "83"))
        case "hidden_text":
            text = stored_text(lay_out(inflate(issued), case.layout))
        case _:
            pass
    scanned = case.condition in ("scan", "rotated", "noisy", "smudged")
    return Document(case.id, pixels, None if scanned else text), issued
