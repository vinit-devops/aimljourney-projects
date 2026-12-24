"""The loop that moves runs forward, and a way to kill it at an exact point."""

import os
from collections import Counter
from pathlib import Path

from .flow import STEPS, Context, NotYet
from .outside import Outside, Permanent, Temporary
from .store import Claim, LostLease, Store

CRASH_POINTS = {
    "claimed": "right after taking the run",
    "step_ran": "after the step's work, before saving it",
    "mid_commit": "inside the transaction, before commit",
    "committed": "right after a checkpoint is saved",
    "effect_taken": "before the request is sent",
    "effect_sent": "after the supplier acted, before noting it",
    "effect_recorded": "after noting the supplier's answer",
}
EXIT_CODE = 86


class Crash:
    """Counts how often each point is passed and ends the process at the chosen visit.

    `os._exit` skips `finally` blocks, `atexit` and buffered output. For the program it's as
    sudden as a kill signal. It doesn't imitate a power cut, where the disk can lose writes too.
    """

    def __init__(self, target: str | None = None) -> None:
        name, _, visit = (target or "").partition(":")
        if name and name not in CRASH_POINTS:
            raise ValueError(f"unknown crash point {name}")
        self.name, self.visit, self.visits = name, int(visit or 1), Counter[str]()

    def __call__(self, point: str) -> None:
        self.visits[point] += 1
        if point == self.name and self.visits[point] == self.visit:
            self.stop()

    def stop(self) -> None:
        os._exit(EXIT_CODE)


class Worker:
    """Works until nothing is left. Time is a number that jumps to the next due moment."""

    def __init__(self, folder: Path, name: str = "w1", now: int = 0, crash: Crash | None = None,
                 idempotent: bool = True, failures: int = 0) -> None:  # fmt: skip
        self.crash = crash or Crash()
        self.store = Store(folder / "runtime.db", self.crash)
        self.outside = Outside(folder / "outside.db", idempotent, failures)
        self.name, self.now = name, now

    def run_until_idle(self) -> int:
        """Returns the simulated time at the end."""
        while (due := self.store.next_due()) is not None:
            self.now = max(self.now, due)  # a real worker would sleep here
            claim = self.store.claim(self.name, self.now)
            while claim:
                claim = self.advance(claim)
            self.deliver()
        return self.now

    def advance(self, claim: Claim) -> Claim | None:
        """Run one step and save it. Every way a step can end is handled here."""
        try:
            context = Context(self.store, self.outside, claim.run_id)
            result = STEPS[claim.step](claim.state, context)
            self.crash("step_ran")
            return self.store.commit(claim, result, self.now)
        except NotYet:
            self.store.release(claim, self.now)
        except Temporary as exc:
            self.store.release(claim, self.now, error=str(exc))
        except Permanent as exc:
            self.store.release(claim, self.now, error=str(exc), final=True)
        except LostLease:
            pass  # someone else is doing this work, and nothing of ours was saved
        return None

    def deliver(self) -> None:
        """Send everything that is due. A crash can repeat a send, so each carries its key."""
        while out := self.store.take_outgoing(self.now):
            try:
                response = self.outside.request(out.key, out.kind, out.payload)
            except (Temporary, Permanent) as exc:
                self.store.send_failed(out, self.now, final=isinstance(exc, Permanent))
                continue
            self.crash("effect_sent")
            self.store.delivered(out.key, response, self.now)
