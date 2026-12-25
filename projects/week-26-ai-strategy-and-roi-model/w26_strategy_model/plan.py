"""Turn forecasts and verdicts into a schedule, then change it when evidence arrives."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from .contracts import Initiative, Measurement, Portfolio
from .forecast import Forecast, remaining, whole
from .risk import Verdict, committee

SEED = 26


@dataclass(frozen=True)
class Slot:
    start: int
    launch: int  # first live month
    stopped: int | None = None  # first month without it


@dataclass
class Plan:
    slots: dict[str, Slot] = field(default_factory=dict)
    left_out: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    initiative: str
    action: str  # continue, stop, look closer
    before: Forecast
    after: Forecast


def people_needed(item: Initiative, slot: Slot, month: int) -> int:
    if slot.stopped is not None and month >= slot.stopped:
        return 0
    if slot.start <= month < slot.launch:
        return item.build_people
    return item.run_people if month >= slot.launch else 0


def load_in(portfolio: Portfolio, slots: Mapping[str, Slot], month: int) -> int:
    return sum(people_needed(portfolio.initiative(n), s, month) for n, s in slots.items())


def dependants(portfolio: Portfolio, name: str) -> set[str]:
    found: set[str] = set()
    while more := {i.id for i in portfolio.initiatives if ({name} | found) & set(i.needs)} - found:
        found |= more
    return found


def judge(portfolio: Portfolio, seed: int = SEED) -> dict[str, tuple[Forecast, Verdict]]:
    """Forecast every initiative as if it started in month 1, so the ranking is fair."""
    result = {}
    for item in portfolio.initiatives:
        verdict = committee(portfolio, item.id)
        launch = 1 + item.build_months
        result[item.id] = (whole(portfolio, item, launch, verdict.cost, seed), verdict)
    return result


def ranking(portfolio: Portfolio, judged: Mapping[str, tuple[Forecast, Verdict]]) -> list[str]:
    """Median result per person-month, counting half of what the item makes possible.

    Half, because the same benefit is claimed again by the dependant itself.
    """

    def score(item: Initiative) -> float:
        later = [n for n in dependants(portfolio, item.id) if judged[n][1].decision != "refused"]
        enabled = sum(max(0.0, judged[n][0].p50) for n in later)
        effort = item.build_people * item.build_months
        return (judged[item.id][0].p50 + 0.5 * enabled) / effort

    return [i.id for i in sorted(portfolio.initiatives, key=score, reverse=True)]


def find_slot(
    portfolio: Portfolio, slots: dict[str, Slot], item: Initiative, first: int
) -> Slot | None:
    for start in range(first, portfolio.roadmap_months - item.build_months + 1):
        trial = slots | {item.id: Slot(start, start + item.build_months)}
        months = range(start, portfolio.roadmap_months + 1)
        if all(load_in(portfolio, trial, m) <= portfolio.capacity for m in months):
            return trial[item.id]
    return None


def make_plan(
    portfolio: Portfolio, seed: int = SEED, now: int = 1, fixed: Mapping[str, Slot] | None = None
) -> Plan:
    """Schedule in ranking order. Anything in `fixed` has begun and keeps its place."""
    judged = judge(portfolio, seed)
    plan = Plan(slots=dict(fixed or {}))
    waiting = [n for n in ranking(portfolio, judged) if n not in plan.slots]
    for name in list(waiting):
        forecast, verdict = judged[name]
        if verdict.decision == "refused":
            plan.left_out[name] = "refused by the risk committee"
        elif forecast.chance < portfolio.start_floor and not dependants(portfolio, name):
            plan.left_out[name] = f"only a {forecast.chance:.0%} chance of a positive result"
    waiting = [n for n in waiting if n not in plan.left_out]
    while waiting:
        gone = set(plan.left_out) | {n for n, s in plan.slots.items() if s.stopped is not None}
        for name in list(waiting):
            if lost := set(portfolio.initiative(name).needs) & gone:
                plan.left_out[name] = f"needs {', '.join(sorted(lost))}, which is not running"
                waiting.remove(name)
                break
        else:
            ready = (n for n in waiting if set(portfolio.initiative(n).needs) <= set(plan.slots))
            name = next(ready, None)
            if name is None:
                plan.left_out |= dict.fromkeys(waiting, "circular dependency")
                break
            item = portfolio.initiative(name)
            first = max([now, *(plan.slots[n].launch for n in item.needs)])
            slot = find_slot(portfolio, plan.slots, item, first)
            if slot:
                plan.slots[name] = slot
            else:
                plan.left_out[name] = "no room for the team in these 12 months"
            waiting.remove(name)
    return plan


def decide(
    portfolio: Portfolio, plan: Plan, evidence: Sequence[Measurement], now: int, seed: int = SEED
) -> list[Decision]:
    """Compare carrying on with stopping, for everything that has been measured."""
    decisions = []
    for name in dict.fromkeys(m.initiative for m in evidence):
        slot = plan.slots.get(name)
        if slot is None or slot.launch >= now:
            raise ValueError(f"{name} is not live before month {now}, so it cannot be measured")
        own = [m for m in evidence if m.initiative == name]
        if any(slot.launch + m.months_live > now for m in own):
            raise ValueError(f"{name} has a measurement from after month {now}")
        item = portfolio.initiative(name)
        before = remaining(portfolio, item, slot.launch, now, [], seed)
        after = remaining(portfolio, item, slot.launch, now, own, seed)
        begun = {n for n in dependants(portfolio, name) if n in plan.slots}
        begun = {n for n in begun if plan.slots[n].start < now}
        action = "stop" if after.chance < portfolio.stop_floor else "continue"
        if after.effective < 20:  # almost no draw fits: the range itself was wrong
            action = "look closer"
        elif action == "stop" and begun:  # its own numbers don't show what others would lose
            action = "look closer"
        decisions.append(Decision(name, action, before, after))
    return decisions


def replan(
    portfolio: Portfolio, plan: Plan, decisions: Sequence[Decision], now: int, seed: int = SEED
) -> Plan:
    """Keep what has begun, end what was stopped, and schedule the rest again."""
    stopped = {d.initiative for d in decisions if d.action == "stop"}
    fixed = {
        name: Slot(s.start, s.launch, now) if name in stopped else s
        for name, s in plan.slots.items()
        if s.start < now
    }
    return make_plan(portfolio, seed, now, fixed)
