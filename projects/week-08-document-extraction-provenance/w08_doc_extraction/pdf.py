"""A strict reader for a small part of the PDF format.

The file is untrusted, so every number in it is a claim to check. Limits apply before memory is
used, and anything outside the supported subset is refused with a reason instead of guessed at.
Not supported: encryption, object streams, cross-reference streams, repair of damaged files.
"""

import re
import zlib
from dataclasses import dataclass
from typing import Any

MAX_FILE = 2_000_000
MAX_OBJECTS = 2_000
MAX_PAGES = 50
MAX_STREAM = 4_000_000  # after decompression
MAX_DEPTH = 20
SPACE = b"\x00\t\n\x0c\r "
DELIMITERS = b"()<>[]{}/%"


class PdfError(ValueError):
    """The file is damaged, uses an unsupported feature or goes over a limit."""


class Name(str):
    """A PDF name such as /Page, kept apart from text strings."""


@dataclass(frozen=True)
class Ref:
    number: int


@dataclass(frozen=True)
class Operator:
    name: str


@dataclass(frozen=True)
class Stream:
    entries: dict[str, Any]
    raw: bytes


class Lexer:
    """Turns bytes into Python values. It serves both the file body and page content."""

    def __init__(self, data: bytes, position: int = 0) -> None:
        self.data, self.position = data, position

    def skip_space(self) -> None:
        while self.position < len(self.data):
            byte = self.data[self.position]
            if byte == ord("%"):
                end = self.data.find(b"\n", self.position)
                self.position = len(self.data) if end < 0 else end
            elif byte in SPACE:
                self.position += 1
            else:
                return

    def value(self, depth: int = 0) -> Any:  # noqa: ANN401
        if depth > MAX_DEPTH:
            raise PdfError("values are nested too deeply")
        self.skip_space()
        rest = self.data[self.position : self.position + 2]
        if not rest:
            raise PdfError("the file ends in the middle of a value")
        if rest == b"<<":
            self.position += 2
            items = self._until(b">>", depth)
            if len(items) % 2 or not all(isinstance(k, Name) for k in items[::2]):
                raise PdfError("a dictionary has a key without a value")
            return dict(zip(items[::2], items[1::2], strict=True))
        if rest[:1] == b"[":
            self.position += 1
            return self._until(b"]", depth)
        if rest[:1] == b"(":
            return self._string()
        if rest[:1] == b"/":
            self.position += 1
            return Name(self._word().decode("latin-1"))
        word = self._word()
        if not word:
            raise PdfError(f"unexpected character {rest[:1]!r}")
        if re.fullmatch(rb"[+-]?\d+", word):
            follow = re.compile(rb"\s+\d+\s+R(?![A-Za-z])").match(self.data, self.position)
            if follow:
                self.position = follow.end()
                return Ref(int(word))
            return int(word)
        if re.fullmatch(rb"[+-]?(\d+\.\d*|\.\d+)", word):
            return float(word)
        return Operator(word.decode("latin-1"))

    def _until(self, end: bytes, depth: int) -> list[Any]:
        items: list[Any] = []
        while True:
            self.skip_space()
            if self.data.startswith(end, self.position):
                self.position += len(end)
                return items
            items.append(self.value(depth + 1))

    def _word(self) -> bytes:
        start = self.position
        while self.position < len(self.data) and self.data[self.position] not in SPACE + DELIMITERS:
            self.position += 1
        return self.data[start : self.position]

    def _string(self) -> str:
        out, depth = bytearray(), 0
        while self.position < len(self.data):
            char = self.data[self.position : self.position + 1]
            self.position += 1
            if char == b"\\":
                out += self.data[self.position : self.position + 1]
                self.position += 1
                continue
            depth += (char == b"(") - (char == b")")
            if depth == 0:
                return out.decode("latin-1")
            if depth > 1 or char != b"(":
                out += char
        raise PdfError("a text string never ends")


class Pdf:
    def __init__(self, data: bytes) -> None:
        if len(data) > MAX_FILE:
            raise PdfError(f"the file is larger than {MAX_FILE} bytes")
        if not data.startswith(b"%PDF-"):
            raise PdfError("this is not a PDF file")
        self.data = data
        self.offsets, self.trailer = self._cross_references()
        if "Encrypt" in self.trailer:
            raise PdfError("encrypted files are not supported")

    def _cross_references(self) -> tuple[dict[int, int], dict[str, Any]]:
        found = re.search(rb"startxref\s+(\d{1,10})\s+%%EOF\s*$", self.data)
        if not found:
            raise PdfError("the end of the file is missing, so it may be cut short")
        head = re.compile(rb"xref\s+0 (\d{1,10})\s*\n").match(self.data, int(found.group(1)))
        if not head:
            raise PdfError("the cross-reference table is not where the file says it is")
        count = int(head.group(1))
        if count > MAX_OBJECTS:
            raise PdfError(f"the file claims more than {MAX_OBJECTS} objects")
        offsets: dict[int, int] = {}
        position = head.end()
        for number in range(count):
            entry = re.fullmatch(rb"(\d{10}) \d{5} ([nf])\s\s", self.data[position : position + 20])
            if not entry:
                raise PdfError("the cross-reference table is damaged")
            if entry.group(2) == b"n":
                offsets[number] = int(entry.group(1))
            position += 20
        lexer = Lexer(self.data, position)
        if lexer.value() != Operator("trailer"):
            raise PdfError("the trailer is missing")
        return offsets, _expect(lexer.value(), dict, "trailer")

    def get(self, value: Any) -> Any:  # noqa: ANN401
        """Follow a reference. Direct values come back unchanged."""
        if not isinstance(value, Ref):
            return value
        if value.number not in self.offsets:
            raise PdfError(f"object {value.number} does not exist")
        lexer = Lexer(self.data, self.offsets[value.number])
        if [lexer.value(), lexer.value(), lexer.value()] != [value.number, 0, Operator("obj")]:
            raise PdfError(f"object {value.number} is not where the table says it is")
        body = lexer.value()
        start = re.compile(rb"\s*stream\r?\n").match(self.data, lexer.position)
        if not start:
            return body
        entries = _expect(body, dict, "stream dictionary")
        length = _expect(self.get(entries.get("Length")), int, "stream length")
        end = start.end() + length
        if length < 0 or not re.compile(rb"\s*endstream").match(self.data, end):
            raise PdfError(f"object {value.number} has the wrong stream length")
        return Stream(entries, self.data[start.end() : end])

    def decode(self, stream: Stream) -> bytes:
        """Decompress in one bounded step, so a tiny file can't expand to fill memory."""
        method = self.get(stream.entries.get("Filter"))
        if method is None:
            return stream.raw
        if method != "FlateDecode":
            raise PdfError(f"stream filter {method} is not supported")
        engine = zlib.decompressobj()
        try:
            out = engine.decompress(stream.raw, MAX_STREAM + 1)
        except zlib.error as exc:
            raise PdfError("compressed data is damaged") from exc
        if len(out) > MAX_STREAM:
            raise PdfError(f"a stream expands past {MAX_STREAM} bytes")
        if not engine.eof:
            raise PdfError("compressed data is cut short")
        return out

    def pages(self) -> list[dict[str, Any]]:
        root = _expect(self.get(self.trailer.get("Root")), dict, "catalog")
        pages: list[dict[str, Any]] = []
        seen: set[Ref] = set()
        waiting = [root.get("Pages")]
        while waiting:
            ref = waiting.pop()
            if not isinstance(ref, Ref) or ref in seen:
                raise PdfError("the page tree is damaged or loops")
            seen.add(ref)
            node = _expect(self.get(ref), dict, "page tree node")
            if node.get("Type") == "Pages":
                waiting += reversed(_expect(self.get(node.get("Kids")), list, "page list"))
            else:
                pages.append(node)
            if len(pages) > MAX_PAGES or len(waiting) > MAX_OBJECTS:
                raise PdfError(f"more than {MAX_PAGES} pages")
        return pages


def _expect(value: Any, kind: type, what: str) -> Any:  # noqa: ANN401
    if not isinstance(value, kind):
        raise PdfError(f"the {what} is missing or has the wrong type")
    return value
