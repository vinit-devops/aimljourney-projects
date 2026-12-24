"""Typed rows, the steps that build a dataset and a small model, and the synthetic data policy."""

import csv
import io
import json
import math
import re
from collections import Counter
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from .ledger import Contract, Params, Step, canonical, digest

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"\+?\d[\d ]{8,}\d")
MAX_SYNTHETIC_SHARE = 0.30
COPY_THRESHOLD = 0.6


class Row(Contract):
    """One support message. The type is the first line of defence for the dataset."""

    id: Annotated[str, Field(pattern=r"^[a-z]+-\d{3}$")]
    text: Annotated[str, Field(min_length=8, max_length=300)]
    label: Literal["billing", "delivery", "account"]
    origin: Literal["recorded", "synthetic"]
    generator: str = ""
    split: Literal["train", "test", ""] = ""

    @model_validator(mode="after")
    def synthetic_rows_name_their_source(self) -> "Row":
        if (self.origin == "synthetic") != bool(self.generator):
            raise ValueError("synthetic rows need a generator, recorded rows must not have one")
        return self


def parse(name: str, data: bytes) -> list[Row]:
    if name.startswith("raw"):
        table = csv.DictReader(io.StringIO(data.decode()))
        return [Row.model_validate({**line, "origin": "recorded"}) for line in table]
    return [Row.model_validate_json(line) for line in data.decode().splitlines()]


def load_rows(data: bytes) -> list[Row]:
    return TypeAdapter(list[Row]).validate_python([json.loads(x) for x in data.splitlines()])


def build_dataset(inputs: dict[str, bytes], params: Params) -> bytes:
    """Merge, redact, drop duplicates and split. The result has one possible byte sequence."""
    excluded = params.get("exclude", [])
    rows: dict[str, Row] = {}
    texts: set[str] = set()
    for name in sorted(inputs):
        for row in parse(name, inputs[name]):
            text = PHONE.sub("[phone]", EMAIL.sub("[email]", row.text)).strip()
            if text.lower() in texts or (isinstance(excluded, list) and row.id in excluded):
                continue
            texts.add(text.lower())
            # The split depends on the ID alone, so a row never moves from test to train.
            in_test = row.origin == "recorded" and int(digest(row.id.encode()), 16) % 4 == 0
            split = "test" if in_test else "train"
            rows[row.id] = row.model_copy(update={"text": text, "split": split})
    return b"".join(canonical(rows[key].model_dump()) for key in sorted(rows))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def train_model(inputs: dict[str, bytes], params: Params) -> bytes:
    """A naive Bayes text classifier stored as word counts, so training has no randomness."""
    counts: dict[str, Counter[str]] = {}
    rows: Counter[str] = Counter()
    for row in load_rows(next(iter(inputs.values()))):
        if row.split == "train":
            rows[row.label] += 1
            counts.setdefault(row.label, Counter()).update(words(row.text))
    return canonical({"rows": rows, "words": counts})


def predict(model: bytes, text: str) -> str:
    data = json.loads(model)
    vocabulary = len({w for table in data["words"].values() for w in table})

    def score(label: str) -> float:
        table = data["words"][label]
        total = sum(table.values()) + vocabulary
        return math.log(data["rows"][label]) + sum(
            math.log((table.get(w, 0) + 1) / total) for w in words(text)
        )

    return max(sorted(data["words"]), key=score)


STEPS: dict[str, Step] = {"build-dataset": build_dataset, "train-model": train_model}
CODE = digest(Path(__file__).read_bytes())


def similarity(a: str, b: str) -> float:
    """Shared word pairs, from 0 to 1. Reworded copies still share most of them."""
    left, right = (set(pairwise(words(x))) for x in (a, b))
    return len(left & right) / len(left | right) if left | right else 0.0


def synthetic_policy(rows: list[Row]) -> list[str]:
    """Check what the row type can't see: shares, places and copies."""
    synthetic = [r for r in rows if r.origin == "synthetic"]
    recorded = [r for r in rows if r.origin == "recorded"]
    problems = [
        f"{r.id} is synthetic and in the test split" for r in synthetic if r.split == "test"
    ]
    train = [r for r in rows if r.split != "test"]
    share = sum(r.origin == "synthetic" for r in train) / max(1, len(train))
    if share > MAX_SYNTHETIC_SHARE:
        problems.append(f"{share:.0%} of the training rows are synthetic, limit 30%")
    for row in synthetic:
        if EMAIL.search(row.text) or PHONE.search(row.text):
            problems.append(f"{row.id} contains contact details")
        close = [r.id for r in recorded if similarity(r.text, row.text) >= COPY_THRESHOLD]
        if close:
            problems.append(f"{row.id} is almost a copy of {close[0]}")
    return problems
