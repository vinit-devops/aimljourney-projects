"""Turn words into named fields, decide which ones a person must check, and answer with a source."""

import difflib
import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .layout import Box, Word, read_document

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class FieldRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    page: int
    label: str
    pattern: str
    asks: list[str]


@dataclass(frozen=True)
class Citation:
    """Enough to find the value again: the exact file, the page and the box."""

    document: str
    page: int
    box: Box

    def __str__(self) -> str:
        return f"{self.document[:8]} p{self.page} [{self.box}]"


@dataclass(frozen=True)
class Field:
    name: str
    value: str | None
    confidence: float
    method: str
    citation: Citation | None
    problems: list[str] = field(default_factory=list)
    machine_value: str | None = None  # what was read, kept when a person corrects it

    @property
    def needs_review(self) -> bool:
        return bool(self.problems)


def load_rules(path: Path = FIXTURES / "fields.json") -> list[FieldRule]:
    return [FieldRule.model_validate(r) for r in json.loads(path.read_text())]


def extract(data: bytes, rules: list[FieldRule], threshold: float = 0.6) -> dict[str, Field]:
    document = hashlib.sha256(data).hexdigest()
    words = read_document(data)
    fields = {r.name: _find(r, words, document, threshold) for r in rules}
    return cross_check(fields)


def _find(rule: FieldRule, words: list[Word], document: str, threshold: float) -> Field:
    lines: dict[int, list[Word]] = {}
    for word in words:
        if word.page == rule.page:
            lines.setdefault(word.line, []).append(word)
    size = len(rule.label.split())
    best: tuple[float, list[Word]] = (0.0, [])
    for line in lines.values():
        read = " ".join(w.text for w in line[:size])
        match = difflib.SequenceMatcher(None, read.lower(), rule.label.lower()).ratio()
        if len(line) > size and match > best[0]:
            best = (match, line[size:])
    if best[0] < 0.75:
        return Field(rule.name, None, 0.0, "none", None, ["label not found"])
    found = best[1]
    value = " ".join(w.text for w in found)
    box = found[0].box
    for word in found[1:]:
        box = box.join(word.box)
    confidence = min(w.confidence for w in found)
    problems = []
    if confidence < threshold:
        problems.append(f"confidence {confidence:.2f} is below {threshold:.2f}")
    if not re.fullmatch(rule.pattern, value):
        problems.append("value has the wrong shape")
    citation = Citation(document, rule.page, box)
    return Field(rule.name, value, confidence, found[0].method, citation, problems)


def cross_check(fields: dict[str, Field]) -> dict[str, Field]:
    """Use facts the document states twice. This catches confident misreadings."""
    numbers = {n: _number(f) for n, f in fields.items()}
    checks = [
        (
            ("gross_weight", "tare_weight", "ticket_net_weight"),
            lambda g, t, n: g - t == n,
            "gross minus tare is not net",
        ),
        (
            ("ticket_net_weight", "report_net_weight"),
            lambda a, b: a == b,
            "ticket and report disagree on net weight",
        ),
    ]
    checked = dict(fields)
    for names, holds, problem in checks:
        values = [numbers.get(n) for n in names]
        if None not in values and not holds(*values):
            for name in names:  # one of them is wrong, and the check can't say which
                old = checked[name]
                checked[name] = replace(old, problems=[*old.problems, problem])
    return checked


def _number(f: Field) -> int | None:
    found = re.fullmatch(r"(\d+) kg", (f.value or "").lower())
    return int(found.group(1)) if found else None


def correct(f: Field, value: str, reviewer: str) -> Field:
    """Record a person's decision. The machine's reading and the location both stay."""
    return replace(
        f,
        value=value,
        method=f"checked by {reviewer}",
        confidence=1.0,
        problems=[],
        machine_value=f.value,
    )


def answer(question: str, fields: dict[str, Field], rules: list[FieldRule]) -> str:
    """Pick the field whose keywords match, and refuse to state a value nobody has checked."""
    asked = set(re.findall(r"[a-z]+", question.lower()))
    score, rule = max(((len(asked & set(r.asks)), r) for r in rules), key=lambda x: x[0])
    if score < 2:
        return "The document has no field for that question."
    found = fields[rule.name]
    if found.needs_review:
        where = f" See {found.citation}." if found.citation else ""
        return f"Waiting for a person to check {rule.name}: {'; '.join(found.problems)}.{where}"
    return f"{found.value} ({found.method}, {found.citation})"


def verify(data: bytes, f: Field) -> bool:
    """Read the file again, look only inside the cited box and compare with the machine's value."""
    if f.citation is None or hashlib.sha256(data).hexdigest() != f.citation.document:
        return False
    inside = [
        w.text
        for w in read_document(data)
        if w.page == f.citation.page and f.citation.box.contains_middle_of(w.box)
    ]
    return " ".join(inside) == (f.machine_value or f.value)
