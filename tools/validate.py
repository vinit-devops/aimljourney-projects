"""Check that every project does what its README says, offline.

    uv run python tools/validate.py                    # all projects
    uv run python tools/validate.py week-01            # projects whose id starts with this
    uv run python tools/validate.py week-01 --update   # rewrite expected/demo.txt, then review it
    uv run python tools/validate.py --links            # also request every public link

For each project: metadata, README contract, objective evidence, demo output compared with
expected/demo.txt under two hash seeds, every documented command, and the test suite.
"""

import argparse
import ast
import difflib
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from catalog import ROOT, Project, load

HEADINGS = [
    "The problem",
    "What you will learn",
    "Architecture",
    "Design decisions and trade-offs",
    "Set up",
    "Run it",
    "Your tasks",
    "Failure modes",
    "Verify your work",
    "Stretch challenges",
    "Optional integrations",
    "References",
]
PLACEHOLDER = re.compile(r"\b(TODO|FIXME|TBD|lorem ipsum|coming soon|placeholder)\b", re.I)
MIN_TESTS = 8


def run(command: list[str], cwd: Path, seed: str = "0") -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as scratch:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": scratch,
            "TMPDIR": scratch,
            "PYTHONHASHSEED": seed,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "TZ": "UTC",
        }
        return subprocess.run(
            command, cwd=cwd, env=env, text=True, capture_output=True, timeout=180
        )


def offline(command: str) -> list[str]:
    """Turn a documented `uv run python -m x` into the same command behind the network guard."""
    args = shlex.split(command)[4:]
    return [sys.executable, str(ROOT / "tools/offline.py"), *args]


def check_readme(project: Project, folder: Path) -> list[str]:
    errors: list[str] = []
    text = (folder / "README.md").read_text()
    found = re.findall(r"^## (.+)$", text, flags=re.M)
    if [h for h in found if h in HEADINGS] != HEADINGS:
        errors.append(f"README sections must include, in order: {', '.join(HEADINGS)}")
    if "```mermaid" not in text:
        errors.append("README needs a mermaid architecture diagram")
    tasks = text.partition("## Your tasks")[2].partition("\n## ")[0]
    if len(re.findall(r"^### ", tasks, flags=re.M)) < 4 or tasks.count("**Done when:**") < 4:
        errors.append("README needs at least four tasks, each with a '**Done when:**' line")
    allowed = {c.run for c in project.commands}
    for block in re.findall(r"```(?:bash|sh)\n(.*?)```", text, flags=re.DOTALL):
        for line in block.splitlines():
            bare = line.split("  #")[0].strip()
            if bare.startswith("uv run python -m w") and bare not in allowed:
                errors.append(f"README command missing from project.json: {bare}")
    for target in re.findall(r"\]\((?!https?://|#|mailto:)([^)#]+)", text):
        if not (folder / target).exists():
            errors.append(f"README links to a missing file: {target}")
    return errors


def check_source(project: Project, folder: Path) -> list[str]:
    errors: list[str] = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if not path.is_file() or "__pycache__" in relative.parts:
            continue
        if path.suffix in {".py", ".md", ".json"} and PLACEHOLDER.search(path.read_text()):
            errors.append(f"placeholder text in {relative}")
        if path.stat().st_size > 400_000:
            errors.append(f"{relative} is larger than 400 KB")
    for objective in project.objectives:
        name, _, test = objective.evidence.partition("::")
        path = folder / name
        nodes = ast.walk(ast.parse(path.read_text())) if path.exists() else []
        if test not in {
            n.name for n in nodes if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }:
            errors.append(f"evidence does not exist: {objective.evidence}")
    return errors


def check_commands(project: Project, folder: Path, update: bool) -> list[str]:
    errors: list[str] = []
    expected = folder / "expected/demo.txt"
    for number, command in enumerate(project.commands):
        result = run(offline(command.run), folder)
        if result.returncode != command.exit_code:
            errors.append(
                f"`{command.run}` exited {result.returncode}, expected {command.exit_code}\n"
                + result.stderr[-1500:]
            )
        elif number == 0:
            if update:
                expected.parent.mkdir(exist_ok=True)
                expected.write_text(result.stdout)
            again = run(offline(command.run), folder, seed="12345")
            if again.stdout != result.stdout:
                errors.append("demo output changes between runs")
            if not expected.exists() or expected.read_text() != result.stdout:
                old = expected.read_text().splitlines() if expected.exists() else []
                diff = difflib.unified_diff(old, result.stdout.splitlines(), lineterm="", n=1)
                errors.append("demo differs from expected/demo.txt\n" + "\n".join(diff)[:1500])
    return errors


def check_tests(folder: Path) -> tuple[int, list[str]]:
    result = run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "tests"], folder)
    passed = re.search(r"(\d+) passed", result.stdout)
    count = int(passed.group(1)) if passed else 0
    errors = []
    if result.returncode:
        errors.append("tests failed\n" + (result.stdout + result.stderr)[-3000:])
    if re.search(r"\d+ (skipped|xfailed)", result.stdout):
        errors.append("tests must not be skipped or marked as expected failures")
    if count < MIN_TESTS:
        errors.append(f"only {count} tests passed, need at least {MIN_TESTS}")
    return count, errors


def validate(project: Project, update: bool) -> tuple[Project, int, float, list[str]]:
    started = time.perf_counter()
    folder = ROOT / "projects" / project.id
    errors = check_commands(project, folder, update)
    errors += check_readme(project, folder) + check_source(project, folder)
    count, test_errors = check_tests(folder)
    return project, count, time.perf_counter() - started, errors + test_errors


def check_links(projects: list[Project]) -> list[str]:
    links: dict[str, str] = {}
    for project in projects:
        text = (ROOT / "projects" / project.id / "README.md").read_text()
        for url in re.findall(r"\]\((https?://[^)\s]+)\)", text):
            links.setdefault(url.partition("#")[0], project.id)
        for slug in project.reading:
            links.setdefault(f"https://aimljourney.com/read/{slug}", project.id)
    links = {u: p for u, p in links.items() if "vinit-devops/aimljourney-projects" not in u}

    def fetch(url: str) -> str | None:
        problem = ""
        for attempt in range(3):
            try:
                with httpx.stream(
                    "GET",
                    url,
                    follow_redirects=True,
                    timeout=20,
                    headers={"User-Agent": "Mozilla/5.0 (link check)"},
                ) as response:
                    if response.status_code < 400:
                        return None
                    if response.status_code == 403:  # publishers often refuse scripts
                        print(f"check by hand, refuses automated requests: {url}")
                        return None
                    problem = str(response.status_code)
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
            time.sleep(1 + attempt)
        return f"{links[url]}: {url} -> {problem}"

    with ThreadPoolExecutor(8) as pool:
        broken = [r for r in pool.map(fetch, sorted(links)) if r]
    print(f"links: {len(links)} checked, {len(broken)} broken")
    return broken


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", nargs="*", help="project ids or id prefixes")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--links", action="store_true")
    args = parser.parse_args()
    projects = [
        p for p in load() if not args.prefix or any(p.id.startswith(x) for x in args.prefix)
    ]
    if not projects:
        print("no matching projects")
        return 1
    failed = tests = 0
    with ThreadPoolExecutor(4) as pool:
        for project, count, seconds, errors in pool.map(
            lambda p: validate(p, args.update), projects
        ):
            tests += count
            failed += bool(errors)
            state = "FAIL" if errors else "ok"
            print(f"{state:4} {project.id}  {count} tests  {seconds:.1f}s")
            for error in errors:
                print("     " + error.replace("\n", "\n     "))
    print(f"{len(projects) - failed}/{len(projects)} projects valid, {tests} tests passed")
    broken = check_links(projects) if args.links else []
    for item in broken:
        print("     " + item)
    return 1 if failed or broken else 0


if __name__ == "__main__":
    sys.exit(main())
