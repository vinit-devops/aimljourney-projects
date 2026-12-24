"""A throwaway copy of the repository. Nothing the agent does reaches the original."""

import hashlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .contracts import FIXTURES, Edit, Task
from .policy import COMMANDS

SAMPLE = FIXTURES / "sample_repo"
CHECK_FILE = '''"""Checks for one task, written by the harness."""

from stockroom.adapters import MemoryStock
from stockroom.domain import *
from stockroom.services import *

import unittest  # Last, so the agent's modules cannot replace it.


def raised(work):
    try:
        work()
    except Exception as exc:
        return type(exc).__name__
    return None


def after_transfer(target, quantity):
    stock = MemoryStock([Item("A-1", 10, 500, 3), Item("B-2", 2, 250, 5)])
    source = "B-2" if quantity > 10 else "A-1"
    error = raised(lambda: transfer(stock, source, target, quantity))
    return error, [item.quantity for item in stock.items()]


class TaskChecks(unittest.TestCase):
    def test_examples(self):
        for text, work, expected in CASES:
            with self.subTest(text):
                self.assertEqual(work(), expected)


CASES = [
'''


class EditError(ValueError):
    """An edit does not fit the file as it is now."""


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root

    def apply(self, edits: tuple[Edit, ...]) -> None:
        """All edits or none. New text is prepared in memory before anything is written."""
        pending: dict[str, str] = {}
        for edit in edits:
            path = self.root / edit.path
            if edit.path not in pending and not path.is_file():
                if edit.old:
                    raise EditError(f"{edit.path} does not exist")
                pending[edit.path] = edit.new
                continue
            text = pending[edit.path] if edit.path in pending else path.read_text()
            if not edit.old or text.count(edit.old) != 1:
                raise EditError(f"the old text must occur exactly once in {edit.path}")
            pending[edit.path] = text.replace(edit.old, edit.new)
        for name, text in pending.items():
            (self.root / name).write_text(text)

    def write_checks(self, cases: list[tuple[str, str]]) -> None:
        rows = "".join(f"    ({code!r}, lambda: {code}, {want}),\n" for code, want in cases)
        (self.root / "task_checks.py").write_text(CHECK_FILE + rows + "]\n")

    def fingerprint(self) -> dict[str, str]:
        files = (p for p in sorted(self.root.rglob("*")) if p.is_file())
        return {
            p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files
        }

    def run(self, command: str = "check", timeout: float = 2.0) -> str | None:
        """Run an allowed command. Return None when it passes, otherwise a short reason."""
        try:
            # An empty env keeps the caller's credentials away. This is not a sandbox: the process
            # still has this user's files and network.
            result = subprocess.run(  # noqa: S603
                [sys.executable, "-B", *COMMANDS[command]],
                cwd=self.root,
                env={},
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return f"stopped after {timeout:g} seconds, is there an endless loop?"
        if result.returncode == 0:
            return None
        lines = result.stderr.splitlines()
        # The first failure is usually enough, and long logs crowd out the task.
        reasons = [x for x in lines if "Error: " in x or "Error, " in x]
        return (reasons or lines or ["the command failed without a message"])[0].strip()


@contextmanager
def workspace(task: Task | None = None) -> Iterator[Workspace]:
    with tempfile.TemporaryDirectory(prefix="stockroom-") as folder:
        root = Path(folder).resolve() / "repo"
        shutil.copytree(SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
        space = Workspace(root)
        if task:
            space.apply((task.seed,))
            space.write_checks(task.visible)
        yield space
