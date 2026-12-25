"""Turn positioned characters into fields, using where things are and not only what they say."""

import re
from dataclasses import dataclass

from .contracts import Box, FieldValue, LineItem, Reading, cents
from .vision import Grid

LABELS = {"INVOICE NO": "number", "DATE": "date", "SUBTOTAL": "subtotal", "TAX": "tax"}
LABELS |= {"TOTAL": "total"}
HEADINGS = ("ITEM", "QTY", "UNIT", "AMOUNT")


@dataclass(frozen=True)
class Phrase:
    text: str
    box: Box
    confidence: float

    @property
    def label(self) -> str | None:
        return LABELS.get(self.text.rstrip(":"))


@dataclass(frozen=True)
class Region:
    kind: str
    box: Box
    phrases: tuple[Phrase, ...]


def phrases(grid: Grid) -> list[Phrase]:
    """Characters separated by at most one blank belong together."""
    found: list[Phrase] = []
    for row, text in enumerate(grid.rows):
        for match in re.finditer(r"\S+(?: \S+)*", text):
            left, right = match.span()
            certainty = float(grid.confidence[row, left:right].min())
            box = Box(left=left, top=row, right=right, bottom=row + 1)
            found.append(Phrase(match.group(), box, certainty))
    # "INVOICE NO: INV-1042" is one run with a colon in it: split label from value.
    return [part for phrase in found for part in _split_label(phrase)]


def _split_label(phrase: Phrase) -> list[Phrase]:
    head, colon, tail = phrase.text.partition(": ")
    if not colon:
        return [phrase]
    b = phrase.box
    middle = b.left + len(head) + 1
    left = Phrase(head, b.model_copy(update={"right": middle}), phrase.confidence)
    right = Phrase(tail, b.model_copy(update={"left": middle + 1}), phrase.confidence)
    return [left, right]


def regions(items: list[Phrase]) -> list[Region]:
    """Cut the page at blank rows, then name each band by what it contains."""
    bands: list[list[Phrase]] = []
    for item in items:
        if bands and item.box.top <= bands[-1][-1].box.top + 1:
            bands[-1].append(item)
        else:
            bands.append([item])
    result: list[Region] = []
    for band in bands:
        words = {p.text for p in band}
        labels = {p.label for p in band}
        if len(words & set(HEADINGS)) >= 2:
            kind = "table"
        elif labels & {"subtotal", "total"}:
            kind = "totals"
        elif labels & {"number", "date"}:
            kind = "header"
        else:
            kind = "title" if not result else "other"
        box = Box(
            left=min(p.box.left for p in band),
            top=band[0].box.top,
            right=max(p.box.right for p in band),
            bottom=band[-1].box.bottom,
        )
        result.append(Region(kind, box, tuple(band)))
    return result


def value_for(label: Phrase, region: Region) -> Phrase | None:
    """Look right first. If the neighbour is another label, the value is underneath."""
    right = [
        p for p in region.phrases if p.box.top == label.box.top and p.box.left > label.box.left
    ]
    if right and right[0].label is None:
        return right[0]
    below = [
        p
        for p in region.phrases
        if p.box.top == label.box.top + 1
        and p.box.left < label.box.right
        and p.box.right > label.box.left
        and p.label is None
    ]
    return below[0] if below else None


def table_lines(region: Region) -> tuple[list[LineItem], int]:
    """Assign each cell to the nearest heading, so column order does not matter."""
    top = next(p.box.top for p in region.phrases if p.text in HEADINGS)
    headings = {p.text: p.box.left for p in region.phrases if p.box.top == top}
    lines: list[LineItem] = []
    unread = 0
    for row in range(top + 1, region.box.bottom):
        cells: dict[str, str] = {}
        for phrase in (p for p in region.phrases if p.box.top == row):
            nearest = min(headings, key=lambda h: abs(headings[h] - phrase.box.left))
            cells[nearest] = phrase.text
        quantity = cells.get("QTY", "")
        unit, amount = cents(cells.get("UNIT", "")), cents(cells.get("AMOUNT", ""))
        if not quantity.isdigit() or unit is None or amount is None or "ITEM" not in cells:
            unread += 1
            continue
        lines.append(
            LineItem(
                description=cells["ITEM"],
                quantity=int(quantity),
                unit_cents=unit,
                amount_cents=amount,
            )
        )
    return lines, unread


def read_layout(grid: Grid) -> Reading:
    fields: dict[str, FieldValue] = {}
    lines: list[LineItem] = []
    unread = 0

    def keep(name: str, phrase: Phrase) -> None:
        fields[name] = FieldValue(
            value=phrase.text, confidence=phrase.confidence, source="vision", box=phrase.box
        )

    for region in regions(phrases(grid)):
        if region.kind == "title":
            keep("vendor", region.phrases[0])
        elif region.kind == "table":
            lines, unread = table_lines(region)
        for phrase in region.phrases:
            if phrase.label and (value := value_for(phrase, region)):
                keep(phrase.label, value)
    return Reading(fields=fields, lines=lines, unread_rows=unread)
