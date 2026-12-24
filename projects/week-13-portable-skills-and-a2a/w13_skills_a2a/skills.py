"""Load skills one layer at a time and count what each layer adds to the context."""

import math
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class SkillError(ValueError):
    """The skill folder is invalid, or a request reached outside it."""


def tokens(text: str) -> int:
    """Rough planning estimate: four characters per token. Real tokenizers differ."""
    return math.ceil(len(text) / 4)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    root: Path

    @property
    def label(self) -> str:
        return f"{self.name}: {self.description}"


def split_skill(text: str) -> tuple[dict[str, str], str]:
    """Read `key: value` frontmatter. This is a small subset of YAML, on purpose."""
    match = re.match(r"---\n(.*?)\n---\n(.*)", text, flags=re.DOTALL)
    if not match:
        raise SkillError("SKILL.md must start with frontmatter between two --- lines")
    fields: dict[str, str] = {}
    for line in match[1].splitlines():
        key, colon, value = line.partition(": ")
        if not colon or key.startswith((" ", "#")):
            raise SkillError(f"unsupported frontmatter line: {line!r}")
        fields[key] = value.strip().strip("\"'")
    return fields, match[2].strip()


def read_label(folder: Path) -> Skill:
    fields, _ = split_skill((folder / "SKILL.md").read_text())
    name, description = fields.get("name", ""), fields.get("description", "")
    if len(name) > 64 or not NAME.fullmatch(name) or name != folder.name:
        raise SkillError(f"{folder.name}: name must be lowercase words and match the folder")
    if not 1 <= len(description) <= 1024:
        raise SkillError(f"{folder.name}: description must be 1 to 1024 characters")
    return Skill(name, description, folder.resolve())


def discover(root: Path = SKILLS) -> dict[str, Skill]:
    found = [read_label(p.parent) for p in sorted(root.glob("*/SKILL.md"))]
    return {skill.name: skill for skill in found}


def safe_path(skill: Skill, relative: str) -> Path:
    """Resolve symlinks and `..` first, then check. Comparing raw strings misses both."""
    try:
        path = (skill.root / relative).resolve()
        inside = path.is_relative_to(skill.root) and path.is_file()
    except (OSError, ValueError) as exc:
        raise SkillError(f"unreadable path: {relative!r}") from exc
    if not inside:
        raise SkillError(f"{skill.name} has no file {relative!r}")
    return path


@dataclass
class Session:
    """What one conversation has loaded so far, with the token cost of each step."""

    skills: dict[str, Skill]
    loaded: list[tuple[str, int]] = field(default_factory=list)

    def __post_init__(self) -> None:
        labels = "\n".join(skill.label for skill in self.skills.values())
        self._add("labels of every skill", labels)

    def _add(self, what: str, text: str) -> str:
        self.loaded.append((what, tokens(text)))
        return text

    @property
    def total(self) -> int:
        return sum(cost for _, cost in self.loaded)

    def open(self, name: str) -> str:
        _, body = split_skill((self.skills[name].root / "SKILL.md").read_text())
        return self._add(f"{name}/SKILL.md body", body)

    def read(self, name: str, relative: str) -> str:
        text = safe_path(self.skills[name], relative).read_text()
        return self._add(f"{name}/{relative}", text)

    def run(self, name: str, script: str, args: Sequence[str], stdin: str) -> str:
        """Only the output enters the context. The script's source costs nothing."""
        result = run_script(self.skills[name], script, args, stdin)
        return self._add(f"output of {name}/{script}", result)


def run_script(skill: Skill, script: str, args: Sequence[str], stdin: str) -> str:
    path = safe_path(skill, script)
    if path.parent != skill.root / "scripts" or path.suffix != ".py":
        raise SkillError("only Python files directly in scripts/ can run")
    # -I ignores the caller's Python settings, and the empty env hides its credentials. The script
    # can still read files and open connections, so this is hygiene, not a sandbox.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(path), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=20,
        env={},
        cwd=skill.root,
    )
    if result.returncode:
        reason = (result.stderr.strip().splitlines() or ["no message"])[-1]
        raise SkillError(f"{path.name} failed: {reason}")
    return result.stdout


def everything_up_front(skills: dict[str, Skill]) -> int:
    """The alternative to progressive disclosure: every text file, in every conversation."""
    files = [p for s in skills.values() for p in sorted(s.root.rglob("*")) if p.is_file()]
    return sum(tokens(p.read_text()) for p in files if p.suffix in {".md", ".py"})
