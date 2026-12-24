"""Labelled cases with a content hash, a fixed split and a history of corrections.

A score only means something next to the exact dataset that produced it. So a dataset is never
edited in place: corrections create a new version that names its parent.
"""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Kind = Literal["single", "multi_hop", "unanswerable"]
Split = Literal["dev", "test"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Case(Strict):
    id: str
    family: str
    kind: Kind
    question: str
    answer: str | None
    evidence: list[str]

    @model_validator(mode="after")
    def label_matches_kind(self) -> "Case":
        expected = self.kind != "unanswerable"
        if (self.answer is not None) != expected or bool(self.evidence) != expected:
            raise ValueError(f"{self.id}: every case needs both unless it is unanswerable")
        if self.kind == "multi_hop" and len(self.evidence) < 2:
            raise ValueError(f"{self.id}: a multi-hop case needs two or more passages")
        return self

    @property
    def split(self) -> Split:
        """Hash the family, so rewordings of one question never land on both sides."""
        return "dev" if hashlib.sha256(self.family.encode()).digest()[0] % 5 < 2 else "test"


class Dataset(Strict):
    version: int
    parent: str | None
    note: str
    cases: list[Case]

    @model_validator(mode="after")
    def ids_are_unique(self) -> "Dataset":
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("case ids must be unique")
        return self

    @property
    def digest(self) -> str:
        return _hash(self.model_dump(mode="json"))

    def select(self, split: Split) -> list[Case]:
        return [c for c in self.cases if c.split == split]


class Correction(Strict):
    """One reviewer's change to one case, tied to the exact label they were looking at."""

    case: str | None
    digest: str | None
    reviewer: str
    action: Literal["fix", "retire", "add"]
    reason: str
    changes: dict[str, Any] = {}


class CorrectionError(ValueError):
    """A correction doesn't fit the dataset. Nothing is applied."""


def case_digest(case: Case) -> str:
    return _hash(case.model_dump(mode="json"))


def apply_corrections(dataset: Dataset, corrections: list[Correction]) -> Dataset:
    """Return the next version. All corrections apply or none do."""
    cases = {c.id: c for c in dataset.cases}
    touched: set[str] = set()
    for item in corrections:
        if item.action == "add":
            new = Case.model_validate(item.changes)
            if new.id in cases:
                raise CorrectionError(f"{new.id} already exists")
            cases[new.id] = new
            continue
        old = cases.get(item.case or "")
        if old is None:
            raise CorrectionError(f"{item.case} is not in version {dataset.version}")
        if old.id in touched:
            raise CorrectionError(f"{old.id} has two corrections; a person must choose")
        if case_digest(old) != item.digest:
            raise CorrectionError(f"{old.id} changed after {item.reviewer} looked at it")
        touched.add(old.id)
        if item.action == "retire":
            del cases[old.id]
            continue
        if not {"id", "family"}.isdisjoint(item.changes):
            raise CorrectionError(f"{old.id}: id and family are fixed, they decide the split")
        cases[old.id] = Case.model_validate({**old.model_dump(), **item.changes})
    return Dataset(
        version=dataset.version + 1,
        parent=dataset.digest,
        note=f"{len(corrections)} corrections from review.",
        cases=list(cases.values()),
    )


def load_dataset(path: Path = FIXTURES / "dataset-v1.json") -> Dataset:
    return Dataset.model_validate_json(path.read_text())


def load_corrections(path: Path = FIXTURES / "corrections.json") -> list[Correction]:
    return [Correction.model_validate(c) for c in json.loads(path.read_text())]


def load_passages(path: Path = FIXTURES / "passages.json") -> dict[str, str]:
    return json.loads(path.read_text())


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:12]
