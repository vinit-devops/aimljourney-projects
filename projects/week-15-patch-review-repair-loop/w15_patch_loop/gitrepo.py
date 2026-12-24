"""A thin wrapper around the real git program, cut off from your own configuration."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

GIT = shutil.which("git") or "git"
# One fixed date makes commit IDs depend on content alone, so a replayed run can be compared.
FIXED_DATE = "2026-01-05T09:00:00+00:00"


class GitError(RuntimeError):
    """Git exited with an error. The message is what git wrote to stderr."""


def isolated_env(home: Path, author: str = "harness") -> dict[str, str]:
    """Build the environment from nothing: no user name, no user hooks, no inherited GIT_DIR."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "LC_ALL": "C",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": f"{author}@example.com",
        "GIT_AUTHOR_DATE": FIXED_DATE,
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": f"{author}@example.com",
        "GIT_COMMITTER_DATE": FIXED_DATE,
    }


@dataclass(frozen=True)
class Repo:
    path: Path
    home: Path

    def git(self, *args: str, author: str = "harness") -> str:
        result = subprocess.run(  # noqa: S603 - fixed program, no shell
            [GIT, *args],
            cwd=self.path,
            env=isolated_env(self.home, author),
            text=True,
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            raise GitError(result.stderr.strip() or f"git {args[0]} exited {result.returncode}")
        return result.stdout.strip()

    def contains(self, ref: str, commit: str) -> bool:
        try:
            self.git("merge-base", "--is-ancestor", commit, ref)
        except GitError:
            return False
        return True


def write_files(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def create_origin(root: Path, seed_files: dict[str, str], hook: str) -> tuple[Repo, Repo]:
    """Create a bare `origin` with a protected main branch, and a clone for the harness.

    The seed commit goes in before the hook is installed. It's the trusted starting point.
    """
    root.mkdir(parents=True, exist_ok=True)
    top = Repo(root, root)
    # An empty --template stops git from copying hooks from the machine's template folder.
    top.git("init", "-q", "--bare", "--template=", "-b", "main", "origin.git")
    top.git("clone", "-q", "--template=", str(root / "origin.git"), "work")
    origin, work = Repo(root / "origin.git", root), Repo(root / "work", root)
    work.git("checkout", "-q", "-B", "main")
    write_files(work.path, seed_files)
    work.git("add", "--all")
    work.git("commit", "-q", "-m", "Seed the shop library", author="maintainer")
    work.git("push", "-q", "origin", "main")
    seed = work.git("rev-parse", "HEAD")
    work.git("checkout", "-q", "--detach")
    (origin.path / "seed").write_text(seed)
    hooks = origin.path / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "update").write_text(hook)
    (hooks / "update").chmod(0o755)
    return origin, work


def open_repos(root: Path) -> tuple[Repo, Repo]:
    return Repo(root / "origin.git", root), Repo(root / "work", root)
