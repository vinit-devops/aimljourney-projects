"""A content-addressed store and a ledger that says how each file was made."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

Params = dict[str, str | int | list[str]]
Step = Callable[[dict[str, bytes], Params], bytes]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LedgerError(ValueError):
    """Something recorded no longer matches what is there."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    """One spelling for each value: sorted keys, no spare spaces, a newline at the end."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return (text + "\n").encode()


class Record(Contract):
    """The manifest of one file: its content, what went in and which code made it."""

    name: str
    version: str
    output: str  # digest of the content
    step: str  # "import" for files that came from outside
    inputs: dict[str, str] = {}  # name@version to digest
    params: Params = {}
    code: str = ""  # digest of the module that holds the step

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"


class Ledger:
    def __init__(self, root: Path) -> None:
        self.blobs = root / "blobs"
        self.records = root / "records"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.records.mkdir(exist_ok=True)

    def read(self, content: str) -> bytes:
        """Fetch by digest and check it again, since files on a disk can change."""
        path = self.blobs / content
        data = path.read_bytes() if path.exists() else b""
        if digest(data) != content:
            raise LedgerError(f"blob {content[:12]} is missing or was changed")
        return data

    def get(self, ref: str) -> Record:
        path = self.records / f"{ref}.json"
        if not path.exists():
            raise LedgerError(f"{ref} is not in the ledger")
        return Record.model_validate_json(path.read_text())

    def all(self) -> list[Record]:
        return [self.get(p.stem) for p in sorted(self.records.glob("*.json"))]

    def add(self, record: Record, data: bytes) -> Record:
        """Store a file with its record. A version, once written, never means anything else."""
        path = self.records / f"{record.ref}.json"
        if path.exists() and self.get(record.ref) != record:
            raise LedgerError(f"{record.ref} already exists with other content")
        (self.blobs / record.output).write_bytes(data)
        path.write_bytes(canonical(record.model_dump()))
        return record

    def import_file(self, name: str, version: str, data: bytes) -> Record:
        record = Record(name=name, version=version, output=digest(data), step="import")
        return self.add(record, data)

    def derive(
        self, name: str, version: str, step: str, run: Step, code: str, refs: list[str], **p: object
    ) -> Record:
        """Run a step and record it in the same call, so nobody can forget the second half."""
        sources = [self.get(ref) for ref in refs]
        params = Record.model_validate(
            {"name": name, "version": version, "output": "", "step": step, "params": p}
        ).params
        data = run({r.ref: self.read(r.output) for r in sources}, params)
        record = Record(
            name=name,
            version=version,
            output=digest(data),
            step=step,
            inputs={r.ref: r.output for r in sources},
            params=params,
            code=code,
        )
        return self.add(record, data)

    def reproduce(self, ref: str, steps: dict[str, Step], code: str) -> bool:
        """Make the file again from its record and compare every byte."""
        record = self.get(ref)
        if record.code != code:
            raise LedgerError(f"{ref} was made by another version of the code")
        inputs = {name: self.read(content) for name, content in record.inputs.items()}
        return digest(steps[record.step](inputs, record.params)) == record.output

    def ancestors(self, ref: str) -> list[str]:
        """Everything this file was made from, nearest first."""
        found: list[str] = []
        queue = list(self.get(ref).inputs)
        while queue:
            current = queue.pop(0)
            if current not in found:
                found.append(current)
                queue += self.get(current).inputs
        return found

    def descendants(self, ref: str) -> list[str]:
        """Everything that was made from this file, directly or not."""
        return [r.ref for r in self.all() if ref in self.ancestors(r.ref)]
