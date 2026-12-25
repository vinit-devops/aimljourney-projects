"""Decide whether a reading can be believed without a person."""

import re
from datetime import date

from .contracts import FIELDS, Reading, cents, money

MIN_CONFIDENCE = 0.45


def problems(reading: Reading, min_confidence: float = MIN_CONFIDENCE) -> list[str]:
    """Every reason not to trust this reading. An empty list means it is consistent."""
    found = [f"{name} missing" for name in FIELDS if name not in reading.fields]
    values = {name: field.value for name, field in reading.fields.items()}
    if "number" in values and not re.fullmatch(r"INV-\d{4}", values["number"]):
        found.append("number has the wrong format")
    if "date" in values:
        try:
            date.fromisoformat(values["date"])
        except ValueError:
            found.append("date is not a date")
    if reading.unread_rows or not reading.lines:
        found.append("table rows could not be read")
    for line in reading.lines:
        if line.quantity * line.unit_cents != line.amount_cents:
            found.append(f"{line.description}: quantity times unit is not the amount")
    amounts = {n: cents(values[n]) for n in ("subtotal", "tax", "total") if n in values}
    found += [f"{name} is not an amount" for name, value in amounts.items() if value is None]
    subtotal, tax, total = (amounts.get(n) for n in ("subtotal", "tax", "total"))
    added = sum(line.amount_cents for line in reading.lines)
    if subtotal is not None and subtotal != added:
        found.append(f"lines add up to {money(added)}, subtotal says {money(subtotal)}")
    if None not in (subtotal, tax, total) and (subtotal or 0) + (tax or 0) != total:
        found.append("subtotal plus tax is not the total")
    found += [
        f"{name} read with low confidence"
        for name, field in reading.fields.items()
        if field.confidence < min_confidence
    ]
    return found


def disagreements(first: Reading, second: Reading) -> list[str]:
    """Fields both routes found but read differently. A missing field is not a disagreement."""
    return [
        f"{name}: text says {first.fields[name].value}, image says {second.fields[name].value}"
        for name in FIELDS
        if name in first.fields
        and name in second.fields
        and first.fields[name].value != second.fields[name].value
    ]
