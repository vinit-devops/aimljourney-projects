"""Plan migration waves, and check a plan somebody else wrote."""

from .contracts import System

PILOT_SHARE = 0.10  # the first wave may touch at most this share of users


class CannotPlan(ValueError):
    pass


def plan_waves(systems: list[System], capacity: int) -> list[list[str]]:
    """Low risk first, prerequisites always in an earlier wave, one-way moves alone."""
    known = {s.id for s in systems}
    if missing := {n for s in systems for n in s.needs} - known:
        raise CannotPlan(f"unknown prerequisites: {', '.join(sorted(missing))}")
    everyone = sum(s.users for s in systems)
    waiting = sorted(systems, key=lambda s: (not s.reversible, s.risk, s.users, s.id))
    done: set[str] = set()
    waves: list[list[str]] = []
    while waiting:
        ready = [s for s in waiting if set(s.needs) <= done]
        if not ready:
            raise CannotPlan(f"circular prerequisites: {', '.join(sorted(s.id for s in waiting))}")
        if not waves:
            ready = [s for s in ready if s.reversible and s.risk == 1]
            ready = [s for s in ready if s.users <= PILOT_SHARE * everyone][:1]
            if not ready:
                raise CannotPlan("no small, low-risk, reversible system to pilot with")
        wave = ready[:capacity] if ready[0].reversible else ready[:1]
        wave = [s for s in wave if s.reversible or len(wave) == 1]
        waves.append([s.id for s in wave])
        done |= {s.id for s in wave}
        waiting = [s for s in waiting if s.id not in done]
    return waves


def plan_problems(systems: list[System], capacity: int, waves: list[list[str]]) -> list[str]:
    by_id = {s.id: s for s in systems}
    placed = [name for wave in waves for name in wave]
    problems = [f"{n} is not a system in this case" for n in placed if n not in by_id]
    problems += [f"{n} is never moved" for n in by_id if n not in placed]
    problems += [f"{n} moves twice" for n in sorted({n for n in placed if placed.count(n) > 1})]
    done: set[str] = set()
    for number, wave in enumerate(waves, 1):
        members = [by_id[n] for n in wave if n in by_id]
        if len(wave) > capacity:
            problems.append(f"wave {number} moves {len(wave)} systems, capacity is {capacity}")
        for system in members:
            if late := set(system.needs) - done:
                problems.append(f"wave {number} moves {system.id} before {', '.join(sorted(late))}")
            if not system.reversible and len(wave) > 1:
                problems.append(f"wave {number} mixes one-way move {system.id} with other changes")
        done |= set(wave)
    first = [by_id[n] for n in waves[0] if n in by_id] if waves else []
    share = sum(s.users for s in first) / max(1, sum(s.users for s in systems))
    if share > PILOT_SHARE:
        problems.append(f"wave 1 touches {share:.0%} of users, a pilot should stay under 10%")
    return problems
