"""Read the embedded text. Exact and cheap, but it only sees the order the file stores."""

import re

from .contracts import FieldValue, LineItem, Reading, cents

_PATTERNS = {
    "number": r"^INVOICE NO:? +(INV-\d+)$",
    "date": r"^DATE:? +(\d{4}-\d\d-\d\d)$",
    "subtotal": r"^SUBTOTAL +(\d+\.\d\d)$",
    "tax": r"^TAX +(\d+\.\d\d)$",
    "total": r"^TOTAL +(\d+\.\d\d)$",
}
_LINE = re.compile(r"^([^\d\n]+?) +(\d+) +(\d+\.\d\d) +(\d+\.\d\d)$", re.M)


def text_tokens(text: str) -> int:
    """About four characters per token. A planning rule for English."""
    return len(text) // 4 + 1


def odd_share(text: str) -> float:
    """Share of characters that a printed invoice would not contain."""
    visible = [c for c in text if not c.isspace()]
    return sum(not c.isascii() for c in visible) / len(visible) if visible else 1.0


def read_text(text: str) -> Reading:
    # The characters are exact when the font map is right, which this route cannot verify.
    found = {
        name: match.group(1)
        for name, pattern in _PATTERNS.items()
        if (match := re.search(pattern, text, re.M))
    }
    if odd_share(text) == 0 and text.strip():
        found["vendor"] = text.splitlines()[0]
    lines = [
        LineItem(
            description=item,
            quantity=int(count),
            unit_cents=cents(unit) or 0,
            amount_cents=cents(amount) or 0,
        )
        for item, count, unit, amount in _LINE.findall(text)
    ]
    fields = {n: FieldValue(value=v, confidence=1.0, source="text") for n, v in found.items()}
    return Reading(fields=fields, lines=lines)
