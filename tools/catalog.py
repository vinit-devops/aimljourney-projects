"""Validate project.json files and build catalog.json, the README index and pyright paths.

uv run python tools/catalog.py          # check that generated files are current
uv run python tools/catalog.py --write  # regenerate them
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/vinit-devops/aimljourney-projects"
START, END = "<!-- index:start -->", "<!-- index:end -->"
Text = Annotated[str, Field(min_length=3)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Objective(Strict):
    topic: Text
    outcome: Text
    evidence: Annotated[str, Field(pattern=r"^tests/[\w/]+\.py::test_\w+$")]


class Command(Strict):
    run: Annotated[str, Field(pattern=r"^uv run python -m w\d\d_\w+")]
    purpose: Text
    exit_code: int = 0


class Integration(Strict):
    name: Text
    cost: Text
    privacy: Text


class Project(Strict):
    id: Annotated[str, Field(pattern=r"^week-\d\d-[a-z0-9-]+$")]
    week: Annotated[int, Field(ge=1, le=40)]
    order: Annotated[int, Field(ge=1, le=5)] = 1
    phase: Text
    week_title: Text
    title: Annotated[str, Field(min_length=8, max_length=80)]
    summary: Annotated[str, Field(min_length=60, max_length=240)]
    difficulty: Literal["beginner", "intermediate", "advanced"]
    hours: Annotated[list[int], Field(min_length=2, max_length=2)]
    package: Annotated[str, Field(pattern=r"^w\d\d_[a-z0-9_]+$")]
    concepts: Annotated[list[Text], Field(min_length=3, max_length=7)]
    objectives: Annotated[list[Objective], Field(min_length=3)]
    commands: Annotated[list[Command], Field(min_length=2)]
    optional_integrations: list[Integration] = []
    reading: Annotated[
        list[Annotated[str, Field(pattern=r"^w\d\d-[a-z0-9-]+$")]], Field(min_length=1)
    ]

    @model_validator(mode="after")
    def consistent(self) -> "Project":
        if self.id[5:7] != f"{self.week:02d}" or self.package[1:3] != f"{self.week:02d}":
            raise ValueError("id, package and week must agree")
        if not 0 < self.hours[0] <= self.hours[1]:
            raise ValueError("hours must be an increasing positive range")
        if self.commands[0].run != f"uv run python -m {self.package} demo":
            raise ValueError("the first command must be the demo")
        return self


def load(root: Path = ROOT) -> list[Project]:
    projects: list[Project] = []
    for folder in sorted((root / "projects").glob("week-*")):
        path = folder / "project.json"
        try:
            project = Project.model_validate_json(path.read_text())
        except (OSError, ValidationError) as exc:
            raise SystemExit(f"{path.relative_to(root)}: {exc}") from exc
        if project.id != folder.name:
            raise SystemExit(f"{folder.name}: id does not match its folder")
        projects.append(project)
    projects.sort(key=lambda p: (p.week, p.order))
    slots = [(p.week, p.order) for p in projects]
    if len(slots) != len(set(slots)):
        raise SystemExit("two projects share the same week and order")
    for field in ("phase", "week_title"):
        for week in {p.week for p in projects}:
            if len({getattr(p, field) for p in projects if p.week == week}) != 1:
                raise SystemExit(f"week {week}: projects disagree on {field}")
    return projects


def catalog(projects: list[Project]) -> str:
    entries = [
        {
            **p.model_dump(
                include={
                    "id", "week", "order", "phase", "week_title", "title", "summary",
                    "difficulty", "hours", "concepts", "reading",
                }
            ),
            "guide_url": f"{REPOSITORY}/blob/main/projects/{p.id}/README.md",
            "code_url": f"{REPOSITORY}/tree/main/projects/{p.id}/{p.package}",
        }
        for p in projects
    ]  # fmt: skip
    data = {"version": 1, "repository": REPOSITORY, "projects": entries}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def index(projects: list[Project]) -> str:
    lines = [START, "", "| Week | Project | Level | Hours |", "| --- | --- | --- | --- |"]
    for p in projects:
        lines.append(
            f"| {p.week} | [{p.title}](projects/{p.id}/README.md)<br>{p.week_title} "
            f"| {p.difficulty} | {p.hours[0]} to {p.hours[1]} |"
        )
    return "\n".join([*lines, "", END])


def pyright_config(projects: list[Project]) -> str:
    data = {
        "include": ["projects", "tools", "conftest.py"],
        "pythonVersion": "3.12",
        "typeCheckingMode": "standard",
        "venvPath": ".",
        "venv": ".venv",
        "extraPaths": ["tools", *(f"projects/{p.id}" for p in projects)],
    }
    return json.dumps(data, indent=2) + "\n"


def outputs(projects: list[Project]) -> dict[Path, str]:
    readme = ROOT / "README.md"
    body = re.sub(
        f"{START}.*?{END}", lambda _: index(projects), readme.read_text(), flags=re.DOTALL
    )
    return {
        ROOT / "catalog.json": catalog(projects),
        ROOT / "pyrightconfig.json": pyright_config(projects),
        readme: body,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--complete", action="store_true", help="require all 40 weeks")
    args = parser.parse_args()
    projects = load()
    weeks = {p.week for p in projects}
    if args.complete and (missing := sorted(set(range(1, 41)) - weeks)):
        print(f"missing weeks: {missing}")
        return 1
    stale = [p for p, text in outputs(projects).items() if not p.exists() or p.read_text() != text]
    if args.write:
        for path, text in outputs(projects).items():
            path.write_text(text)
    elif stale:
        print("stale generated files: " + ", ".join(p.name for p in stale))
        return 1
    print(f"{len(projects)} projects across {len(weeks)} weeks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
