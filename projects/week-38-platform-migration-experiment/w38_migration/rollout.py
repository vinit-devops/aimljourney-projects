"""Shadow first, then a growing canary that can end itself."""

import hashlib
from collections import Counter
from dataclasses import dataclass, field

from .sequential import Difference
from .traffic import Router, Ticket

STAGES = (0.05, 0.25, 0.5)
STAGE_SIZE = 3000
LOOK_EVERY = 250
MARGIN = 0.01  # We accept at most one more misrouted ticket in a hundred, on average.
SAFETY_MARGIN = 0.05
MAX_CRASHES = 5


@dataclass(frozen=True)
class Shadow:
    seen: int
    crashes: int
    differ: dict[str, tuple[int, int]]  # Old queue to (answers that differ, tickets).

    @property
    def passed(self) -> bool:
        """Shadow traffic proves that it runs. It can't say which of two answers is right."""
        return self.crashes <= self.seen * 0.001


def shadow(old: Router, new: Router, traffic: list[Ticket]) -> Shadow:
    """Ask both, use only the old answer, and write down where they disagree."""
    seen, differ, crashes = Counter[str](), Counter[str](), 0
    for ticket in traffic:
        served = old(ticket.text)
        seen[served] += 1
        try:
            differ[served] += new(ticket.text) != served
        except Exception:
            crashes += 1
    return Shadow(len(traffic), crashes, {q: (differ[q], n) for q, n in sorted(seen.items())})


def in_canary(ticket_id: int, share: float) -> bool:
    """The same sender always gets the same version, and stays in when the share grows."""
    number = int.from_bytes(hashlib.sha256(f"router-v2:{ticket_id}".encode()).digest()[:8])
    return number / 2**64 < share


@dataclass
class Canary:
    decision: str = "hold"
    reason: str = "traffic ended without enough evidence"
    seen: int = 0
    on_new: int = 0
    crashes: int = 0
    stages: list[tuple[float, int]] = field(default_factory=list)
    all_tickets: Difference = field(default_factory=lambda: Difference(expected=0.25))
    safety: Difference = field(default_factory=lambda: Difference(expected=0.2))


def canary(old: Router, new: Router, traffic: list[Ticket]) -> Canary:
    """Send a growing share to the new version. Look often, and stop as soon as it is justified."""
    run = Canary()
    for ticket in traffic:
        stage = min(run.seen // STAGE_SIZE, len(STAGES) - 1)
        share = STAGES[stage]
        if len(run.stages) == stage:
            run.stages.append((share, run.seen))
        chosen = in_canary(ticket.id, share)
        answer = None
        if chosen:
            run.on_new += 1
            try:
                answer = new(ticket.text)
            except Exception:
                run.crashes += 1  # The customer still gets an answer from the old version.
        # A crash counts as a wrong answer of the new version, even though the old one stepped in.
        wrong = (answer if chosen else old(ticket.text)) != ticket.queue
        run.seen += 1
        run.all_tickets.add(chosen, wrong, share)
        if ticket.queue == "safety":
            run.safety.add(chosen, wrong, share)
        if run.crashes > MAX_CRASHES:
            run.decision, run.reason = "rollback", f"{run.crashes} crashes"
            return run
        if run.seen % LOOK_EVERY == 0 and _decide(run, last_stage=stage == len(STAGES) - 1):
            return run
    return run


def _decide(run: Canary, last_stage: bool) -> bool:
    """Harm ends the canary at any stage. Success has to wait for the last one."""
    low, high = run.all_tickets.interval()
    safety_low, safety_high = run.safety.interval()
    if safety_low > 0:
        run.decision, run.reason = "rollback", "more safety tickets go to the wrong queue"
    elif low > 0:
        run.decision, run.reason = "rollback", "more tickets go to the wrong queue"
    elif last_stage and high < MARGIN and safety_high < SAFETY_MARGIN:
        run.decision, run.reason = "promote", "both upper limits are inside the margins"
    return run.decision != "hold"
