"""Build search filters safely, and evaluate the small part of OData this project uses."""

import re
import uuid
from collections.abc import Callable, Iterable

Document = dict[str, object]
Test = Callable[[Document], bool]
TOKENS = re.compile(
    r"\s*(?:(?P<text>'(?:[^']|'')*')|(?P<sign>[(),:/])|(?P<word>[A-Za-z_][\w.]*))", re.ASCII
)


class BadFilter(ValueError):
    pass


def quote(value: str) -> str:
    """An OData string literal. A quote inside is written twice, so it can't end the text."""
    return "'" + value.replace("'", "''") + "'"


def group_filter(groups: Iterable[str]) -> str:
    """The documented security filter shape. Ids must be GUIDs, so nothing else gets in."""
    checked = sorted(str(uuid.UUID(g)) for g in groups)
    return f"group_ids/any(g:search.in(g, {quote(','.join(checked))}))"


def build_filter(groups: Iterable[str], category: str | None) -> str:
    """The permission part is always there and always in its own parentheses."""
    allowed = f"({group_filter(groups)})"
    return allowed if category is None else f"{allowed} and (category eq {quote(category)})"


def naive_filter(groups: Iterable[str], category: str | None) -> str:
    """How not to do it: text pasted between quotes. Kept for the demo and the tests."""
    allowed = group_filter(groups)
    return allowed if category is None else f"{allowed} and category eq '{category}'"


class _Parser:
    """`and` binds tighter than `or`, as in OData. That is what makes the injection work."""

    def __init__(self, text: str) -> None:
        self.items: list[str] = []
        position = 0
        text = text.rstrip()
        while position < len(text):
            found = TOKENS.match(text, position)
            if not found:
                raise BadFilter(f"unexpected text at position {position}")
            self.items.append(found.group().strip())
            position = found.end()

    def take(self, *expected: str) -> str:
        if not self.items or (expected and self.items[0] not in expected):
            raise BadFilter(f"expected {' or '.join(expected) or 'more text'}")
        return self.items.pop(0)

    def text(self) -> str:
        item = self.take()
        if not item.startswith("'"):
            raise BadFilter(f"expected a quoted text, found {item}")
        return item[1:-1].replace("''", "'")

    def either(self) -> Test:
        tests = [self.both()]
        while self.items[:1] == ["or"]:
            self.take()
            tests.append(self.both())
        return lambda d: any(t(d) for t in tests)

    def both(self) -> Test:
        tests = [self.single()]
        while self.items[:1] == ["and"]:
            self.take()
            tests.append(self.single())
        return lambda d: all(t(d) for t in tests)

    def single(self) -> Test:
        if self.items[:1] == ["("]:
            self.take()
            inner = self.either()
            self.take(")")
            return inner
        name = self.take()
        operator = self.take("eq", "ne", "/")
        if operator == "/":
            return self.any_in(name)
        value = self.text()
        return lambda d: (d.get(name) == value) == (operator == "eq")

    def any_in(self, name: str) -> Test:
        for expected in ("any", "("):
            self.take(expected)
        variable = self.take()
        for expected in (":", "search.in", "(", variable, ","):
            self.take(expected)
        wanted = {v for v in re.split(r"[ ,]+", self.text()) if v}
        self.take(")")
        self.take(")")

        def test(document: Document) -> bool:
            values = document.get(name)
            return isinstance(values, list) and bool(wanted & set(values))

        return test


def compile_filter(text: str) -> Test:
    parser = _Parser(text)
    test = parser.either()
    if parser.items:
        raise BadFilter(f"left over: {' '.join(parser.items)}")
    return test
