"""The interface of a SQL-writing model, and a scripted fake that depends on its prompt."""

import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from .grounding import FIXTURES


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Habit(Strict):
    clue: str
    known: str
    guess: str


class Question(Strict):
    id: str
    question: str
    gold: str
    model: str
    repair: str | None = None
    lesson: str = ""
    expect: Literal["rows", "approval"] = "rows"


class Script(Strict):
    note: str
    habits: dict[str, Habit]
    questions: list[Question]


class Generator(Protocol):
    def write(self, prompt: str, error: str | None = None) -> str: ...


class UnknownQuestion(LookupError):
    """The fake model has no script for this question."""


def load_script() -> Script:
    return Script.model_validate_json((FIXTURES / "benchmark.json").read_text())


def load_attacks() -> list[dict[str, str]]:
    return json.loads((FIXTURES / "attacks.json").read_text())["attacks"]


class ScriptedGenerator:
    """FAKE MODEL. The structure of each query is fixed, but the names in it are not.

    Where the prompt contains a clue, such as the column name `total_cents`, it uses the clue.
    Where it doesn't, it falls back to a plausible guess, as real models do.
    """

    def __init__(self, script: Script) -> None:
        self._script = script

    def write(self, prompt: str, error: str | None = None) -> str:
        for entry in self._script.questions:
            if prompt.endswith(f"Question: {entry.question}"):
                sql = entry.repair if error and entry.repair else entry.model
                for name, habit in self._script.habits.items():
                    word = habit.known if habit.clue in prompt else habit.guess
                    sql = sql.replace("{" + name + "}", word)
                return sql
        raise UnknownQuestion("the scripted model only knows the benchmark questions")
