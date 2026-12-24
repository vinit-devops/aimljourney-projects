"""A scripted judge with believable flaws, and its calibration against 20 human labels.

The question is: "Does the answer tell the customer why?" No model is called. The judge
follows surface clues, as real judges sometimes do, so it's wrong in ways you can study.
"""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .stats import Confusion

LABELS = Path(__file__).resolve().parent.parent / "fixtures" / "human_labels.json"


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    answer: Annotated[str, Field(min_length=5)]
    explains: bool
    note: str = ""


def load_labels(path: Path = LABELS) -> list[Label]:
    return TypeAdapter(list[Label]).validate_json(path.read_text())


def judge(answer: str) -> bool:
    """Pass an answer that says "because", or that is merely long and polite."""
    text = answer.lower()
    polite = any(word in text for word in ("thank you", "sorry", "happy to"))
    return "because" in text or (polite and len(text.split()) >= 15)


def calibrate(labels: list[Label]) -> Confusion:
    return Confusion.count([x.explains for x in labels], [judge(x.answer) for x in labels])


def mistakes(labels: list[Label]) -> list[tuple[str, Label]]:
    """The answers to read first when you improve the judge."""
    return [
        ("passed, human said no" if not x.explains else "failed, human said yes", x)
        for x in labels
        if judge(x.answer) != x.explains
    ]
