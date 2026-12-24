"""Tell the model which tables exist, at three levels of detail."""

import json
from pathlib import Path
from typing import Literal

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Level = Literal["none", "names", "full"]
LEVELS: tuple[Level, ...] = ("none", "names", "full")


def describe_schema(level: Level) -> str:
    """`names` lists tables and columns. `full` adds units, formats and allowed values."""
    if level == "none":
        return ""
    views = json.loads((FIXTURES / "schema.json").read_text())["views"]
    lines = []
    for name, view in views.items():
        if level == "names":
            lines.append(f"{name}({', '.join(view['columns'])})")
            continue
        lines.append(f"{name}: {view['about']}")
        lines += [
            f"  {column}" + (f": {note}" if note else "")
            for column, note in view["columns"].items()
        ]
    return "\n".join(lines)


def make_prompt(question: str, level: Level) -> str:
    rules = "Write one SQLite SELECT statement. Use only the tables below."
    return f"{rules}\n{describe_schema(level)}\nQuestion: {question}"
