"""Execution accuracy: run the model's SQL and the reference SQL, then compare the results."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .analyst import Analyst
from .generator import Question, Script, ScriptedGenerator
from .grounding import Level
from .guard import NeedsApproval, Refused, Rows, run_guarded

Outcome = Literal["correct", "wrong result", "lucky", "error"]


@dataclass(frozen=True)
class Score:
    question: Question
    outcome: Outcome
    detail: str
    repaired: bool = False


def same_result(expected: Rows, actual: Rows, ordered: bool) -> bool:
    """Compare values, not column names. Row order counts only if the question asks for one."""

    def tidy(rows: Rows) -> list[tuple[object, ...]]:
        return [tuple(round(v, 6) if isinstance(v, float) else v for v in r) for r in rows.rows]

    left, right = tidy(expected), tidy(actual)
    return left == right if ordered else Counter(left) == Counter(right)


def score(question: Question, databases: list[Path], tenant: str, analyst: Analyst) -> Score:
    """Correct means correct on every database. One match can be a coincidence."""
    matches = []
    repaired = False
    for path in databases:
        analyst.database = path
        try:
            answer = analyst.ask(question.question, tenant, "benchmark")
        except NeedsApproval as held:
            right = question.expect == "approval"
            return Score(question, "correct" if right else "error", held.message)
        except Refused as problem:
            return Score(question, "error", problem.message)
        if question.expect == "approval":
            return Score(question, "wrong result", "sensitive data was read without approval")
        repaired |= answer.repaired
        gold = run_guarded(path, tenant, question.gold)
        ordered = "ORDER BY euros" in question.gold
        matches.append(same_result(gold, answer.rows, ordered))
    if all(matches):
        return Score(question, "correct", "", repaired)
    if any(matches):
        where = f"matches on {sum(matches)} of {len(matches)} databases"
        return Score(question, "lucky", where, repaired)
    return Score(question, "wrong result", "", repaired)


def run_benchmark(script: Script, databases: list[Path], tenant: str, level: Level) -> list[Score]:
    analyst = Analyst(databases[0], ScriptedGenerator(script), level=level)
    return [score(question, databases, tenant, analyst) for question in script.questions]
