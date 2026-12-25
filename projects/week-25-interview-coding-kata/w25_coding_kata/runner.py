"""Load an answer from a folder, run its check and keep time."""

import importlib.util
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from . import checks

ROOT = Path(__file__).resolve().parent.parent
SOLUTIONS = ROOT / "w25_coding_kata" / "solutions"
STARTER = ROOT / "starter"
WRONG = ROOT / "wrong"


@dataclass(frozen=True)
class Problem:
    name: str
    attribute: str  # the function or class the file must define
    topic: str
    minutes: int
    story: str
    check: Callable[..., checks.Check]


PROBLEMS = {
    p.name: p
    for p in [
        Problem("build_order", "build_order", "graph", 20,
                "Order pipeline steps by what they need", checks.check_build_order),
        Problem("find_cycle", "find_cycle", "graph", 25,
                "Name a loop of agents calling each other", checks.check_find_cycle),
        Problem("merge_top_k", "merge_top_k", "heap", 25,
                "Merge ranked results from search shards", checks.check_merge_top_k),
        Problem("schedule", "schedule", "heap", 25,
                "Pick the next request for a model worker", checks.check_schedule),
        Problem("pack_context", "pack_context", "dp", 30,
                "Fit the most useful passages in a budget", checks.check_pack_context),
        Problem("edit_script", "edit_script", "dp", 35,
                "Shortest diff between two prompts", checks.check_edit_script),
        Problem("longest_window", "longest_window", "window", 20,
                "Longest run of turns that fits", checks.check_longest_window),
        Problem("ttl_cache", "TTLCache", "design", 40,
                "Answer cache with size and age limits", checks.check_ttl_cache),
        Problem("rate_limiter", "RateLimiter", "design", 35,
                "Token bucket per tenant", checks.check_rate_limiter),
    ]
}  # fmt: skip


@dataclass(frozen=True)
class Outcome:
    status: str  # passed, not started, failed, crashed, timed out, missing
    cases: int = 0
    detail: str = ""
    given: str = ""


def judge(problem: Problem, path: Path) -> Outcome:
    """Run one check in this process. Only for code that is known to stop."""
    if not path.exists():
        return Outcome("missing", detail=f"no file {path.name}")
    given, cases = "", 0
    try:
        spec = importlib.util.spec_from_file_location(f"answer_{path.stem}", path)
        if spec is None or spec.loader is None:
            return Outcome("missing", detail=f"cannot load {path.name}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        check = problem.check(getattr(module, problem.attribute))
        while True:
            given = next(check)
            cases += 1
    except StopIteration as end:
        if end.value is None:
            return Outcome("passed", cases)
        return Outcome("failed", cases, str(end.value), given)
    except NotImplementedError:
        return Outcome("not started", cases)
    except Exception as exc:  # an answer may raise anything, and that is a result
        return Outcome("crashed", cases, f"{type(exc).__name__}: {exc}", given)


def judge_safely(problem: Problem, path: Path, seconds: float = 20) -> Outcome:
    """Run the check in another process, so an endless loop can be stopped."""
    command = [sys.executable, "-m", "w25_coding_kata", "judge", problem.name, str(path.resolve())]
    try:
        done = subprocess.run(  # noqa: S603  fixed command, no shell
            command, cwd=ROOT, capture_output=True, text=True, timeout=seconds
        )
    except subprocess.TimeoutExpired:
        return Outcome("timed out", detail=f"stopped after {seconds:g} seconds")
    try:
        return Outcome(**json.loads(done.stdout.splitlines()[-1]))
    except (IndexError, ValueError, TypeError):
        return Outcome("crashed", detail=(done.stderr.strip().splitlines() or ["no result"])[-1])


def as_json(outcome: Outcome) -> str:
    return json.dumps(asdict(outcome))


def start(problem: Problem, folder: Path, now: float | None = None) -> tuple[Path, bool]:
    """Copy the starter and start the clock. An existing answer is never overwritten."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{problem.name}.py"
    if target.exists():
        return target, False
    target.write_text((STARTER / target.name).read_text())
    clock = folder / "started.json"
    times = json.loads(clock.read_text()) if clock.exists() else {}
    times[problem.name] = time.time() if now is None else now
    clock.write_text(json.dumps(times))
    return target, True


def minutes_used(problem: Problem, folder: Path, now: float | None = None) -> float | None:
    clock = folder / "started.json"
    times = json.loads(clock.read_text()) if clock.exists() else {}
    if problem.name not in times:
        return None
    return ((time.time() if now is None else now) - times[problem.name]) / 60
