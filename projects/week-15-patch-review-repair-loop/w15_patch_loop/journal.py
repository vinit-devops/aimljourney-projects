"""The run journal: an append-only file that is enough to continue after a crash."""

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

Data = dict[str, str | int | bool | list[str]]


class JournalError(ValueError):
    """The journal was changed after it was written, or belongs to another run."""


@dataclass(frozen=True)
class Event:
    seq: int
    kind: str
    feature: str
    data: Data = field(default_factory=dict)
    previous: str = ""

    def body(self) -> dict[str, object]:
        return {
            "seq": self.seq,
            "kind": self.kind,
            "feature": self.feature,
            "data": self.data,
            "previous": self.previous,
        }

    @property
    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.body(), sort_keys=True).encode()).hexdigest()


class Journal:
    """One JSON object per line. Each line carries the digest of the line before it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.events: list[Event] = []
        self.dropped_tail = False
        if path.exists():
            self._load()

    def _load(self) -> None:
        lines = self.path.read_bytes().split(b"\n")
        # A complete file ends with a newline, so anything after the last one is a torn write.
        tail = lines.pop()
        previous = ""
        for number, line in enumerate(lines):
            try:
                raw = json.loads(line)
                digest = raw.pop("digest")
                event = Event(**raw)
            except (ValueError, TypeError, KeyError) as exc:
                raise JournalError(f"line {number + 1} is not a journal event") from exc
            if event.seq != number or event.previous != previous or event.digest != digest:
                raise JournalError(f"line {number + 1} doesn't follow from the line before it")
            previous = digest
            self.events.append(event)
        if tail:
            self.dropped_tail = True
            with self.path.open("r+b") as file:
                file.truncate(self.path.stat().st_size - len(tail))

    def append(self, kind: str, feature: str = "", **data: str | int | bool | list[str]) -> Event:
        previous = self.events[-1].digest if self.events else ""
        event = Event(len(self.events), kind, feature, data, previous)
        line = json.dumps({**event.body(), "digest": event.digest}, sort_keys=True) + "\n"
        with self.path.open("a") as file:
            file.write(line)
            file.flush()
            os.fsync(file.fileno())  # survive a power cut, not only a killed process
        self.events.append(event)
        return event

    def of(self, feature: str) -> list[Event]:
        return [e for e in self.events if e.feature == feature]
