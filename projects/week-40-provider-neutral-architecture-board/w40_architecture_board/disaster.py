"""An outage exercise on a simulated clock. One tick is one minute and nothing really fails.

The rules (probe, count failures, switch, copy with a delay) are the ones that real failover
uses. The durations are inputs, so the result is only as good as the numbers a team brings.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from .contracts import Design

Failure = Literal["region", "provider"]
OUTAGE_MINUTES = 240
ENOUGH = 0.95  # Share of requests that must work before we call it recovered.


@dataclass(frozen=True)
class Drill:
    """RTO: minutes until service is back. RPO: minutes of written work that are gone."""

    rto: int
    rpo: int
    timeline: list[str]


def run_drill(design: Design, failure: Failure, start: int, outage: int = OUTAGE_MINUTES) -> Drill:
    """Break something at minute `start` and watch until requests work again."""
    can_switch = failure == "region" or design.model_routes == 2
    misses, ready_at = 0, None
    timeline = [f"+0 {failure} fails"]
    minute = start
    while True:
        back = minute >= start + outage
        switched = ready_at is not None and minute >= ready_at
        share = 1.0 if back else 0.0
        if switched and not back:
            share = 1.0 if failure == "region" else design.second_route_share
        if share >= ENOUGH:
            break
        if minute % design.probe_every_minutes == 0 and ready_at is None and can_switch:
            misses += 1
            if misses == design.failures_to_switch:
                restoring = failure == "region" and design.regions == 1
                ready_at = minute + design.switch_minutes
                ready_at += design.restore_minutes if restoring else 0
                action = "start restoring a backup" if restoring else "switch over"
                timeline.append(f"+{minute - start} {misses} failed checks, {action}")
        if switched and minute == ready_at:
            timeline.append(f"+{minute - start} second route carries only {share:.0%}")
        minute += 1
    rto = minute - start
    timeline.append(f"+{rto} service is back")
    if failure == "provider" or rto >= outage:
        return Drill(rto, 0, timeline)  # The original data is still there.
    if design.regions == 2:
        kept_until = start - design.replication_minutes
    else:
        kept_until = start - start % design.backup_every_minutes
    timeline.append(f"+{rto} {start - kept_until} minutes of work are gone")
    return Drill(rto, start - kept_until, timeline)


def worst_drill(design: Design, failure: Failure) -> tuple[Drill, int]:
    """Try every starting minute of one day. A single lucky exercise proves little."""
    drills = [(run_drill(design, failure, 1440 + m), m) for m in range(0, 1440)]
    return max(drills, key=lambda d: (d[0].rto, d[0].rpo, -d[1]))


def worst_loss(design: Design) -> int:
    """The worst RPO can happen at a different minute from the worst RTO."""
    return max(run_drill(design, "region", 1440 + m).rpo for m in range(0, 1440))


def rto_spread(design: Design, failure: Failure) -> Counter[int]:
    return Counter(run_drill(design, failure, 1440 + m).rto for m in range(0, 1440))
