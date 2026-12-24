"""Kill real processes, revive a stale worker, cancel at awkward moments, compare memory."""

import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .flow import STEPS, Context
from .outside import Outside
from .store import LEASE, LostLease, Store
from .worker import CRASH_POINTS, EXIT_CODE, Crash, Worker

PROJECT = Path(__file__).resolve().parent.parent


@contextmanager
def scratch() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as folder:
        yield Path(folder)


def start(folder: Path, run_id: str = "run-1", machine: str = "pump-4") -> None:
    Store(folder / "runtime.db").create(run_id, {"machine": machine}, "look_up")


def spawn(folder: Path, crash: str | None, idempotent: bool = True) -> int:
    """Run a worker in a separate Python process and return its exit code."""
    command = [sys.executable, "-m", "w10_durable_runtime", "worker", str(folder)]
    command += ["--crash", crash] if crash else []
    command += [] if idempotent else ["--receiver", "naive"]
    env = {**os.environ, "PYTHONPATH": str(PROJECT)}
    return subprocess.run(command, env=env, check=False, timeout=60).returncode  # noqa: S603


@dataclass(frozen=True)
class CrashResult:
    point: str
    killed: bool
    status: str
    orders: int
    messages: int
    model_calls: int
    checkpoints: int


def crash_and_recover(point: str, idempotent: bool = True) -> CrashResult:
    """Start a run, kill its worker at `point`, start a new worker and look at the damage."""
    with scratch() as folder:
        start(folder)
        killed = spawn(folder, point, idempotent) == EXIT_CODE
        if spawn(folder, None, idempotent) != 0:
            raise RuntimeError("the second worker failed")
        store, outside = Store(folder / "runtime.db"), Outside(folder / "outside.db")
        return CrashResult(
            point=point,
            killed=killed,
            status=store.run("run-1")["status"],
            orders=len(outside.effects("place_order")),
            messages=len(outside.effects("send_message")),
            model_calls=outside.total("model calls"),
            checkpoints=len(store.history("run-1")),
        )


def all_visits() -> list[str]:
    """Every place where one uninterrupted run can be killed."""
    with scratch() as folder:
        start(folder)
        crash = Crash()
        Worker(folder, crash=crash).run_until_idle()
        return [f"{p}:{n}" for p in CRASH_POINTS for n in range(1, crash.visits[p] + 1)]


@dataclass(frozen=True)
class StaleResult:
    refused: bool
    status_after: str  # of a run that B had already finished
    orders: int


def stale_worker(fenced: bool) -> StaleResult:
    """Worker A pauses with a finished step in hand. B takes over and finishes. A wakes up."""
    with scratch() as folder:
        start(folder)
        a = Store(folder / "runtime.db", fenced=fenced)
        outside = Outside(folder / "outside.db")
        claim = a.claim("A", now=0)
        while claim and claim.step != "order":
            result = STEPS[claim.step](claim.state, Context(a, outside, claim.run_id))
            claim = a.commit(claim, result, now=0)
        if claim is None:
            raise RuntimeError("the run ended early")
        held = STEPS["order"](claim.state, Context(a, outside, claim.run_id))
        Worker(folder, name="B", now=LEASE + 1).run_until_idle()  # A's lease has run out
        try:
            a.commit(claim, held, now=LEASE + 60)
            refused = False
        except LostLease:
            refused = True
        status = a.run("run-1")["status"]
        Worker(folder, name="C", now=LEASE * 4).run_until_idle()
        return StaleResult(
            refused=refused,
            status_after=status,
            orders=len(outside.effects("place_order")),
        )


def cancel_at(moment: str) -> tuple[str, int, int]:
    """Cancel before the order, while it is being sent, or after. Returns the end state."""
    with scratch() as folder:
        start(folder)
        worker = Worker(folder)
        store = worker.store
        if moment != "before the order":
            claim = store.claim("w1", 0)
            while claim:
                claim = worker.advance(claim)  # stops at confirm, waiting for the supplier
            out = store.take_outgoing(0)
            if out is None:
                raise RuntimeError("no order was waiting")
            answer = worker.outside.request(out.key, out.kind, out.payload)
            if moment == "after the order":
                store.delivered(out.key, answer, 0)
        store.request_cancel("run-1")
        worker.run_until_idle()
        done = worker.outside
        return (
            store.run("run-1")["status"],
            len(done.effects("place_order")),
            len(done.effects("cancel_order")),
        )


def memory_and_checkpoints() -> list[str]:
    """Two runs for one machine. The first one's history is deleted between them."""
    with scratch() as folder:
        lines: list[str] = []
        for run_id in ("run-1", "run-2"):
            start(folder, run_id)
            worker = Worker(folder)
            before = worker.outside.total("model calls")
            worker.run_until_idle()
            calls = worker.outside.total("model calls") - before
            steps = " ".join(r["step"] for r in worker.store.history(run_id))
            lines.append(f"{run_id}: {calls} model calls, steps {steps}")
            if run_id == "run-1":
                worker.store.prune(run_id)
                left = len(worker.store.history(run_id))
                fact = worker.store.recall("pump-4", "part that fits")
                lines.append(f"run-1 pruned: {left} checkpoints left, memory still says {fact}")
        return lines
