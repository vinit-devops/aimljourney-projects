"""Write the strategy RFC, the roadmap and the runbook index from the same data."""

from collections.abc import Sequence

from .contracts import Portfolio
from .plan import Decision, Plan, judge, load_in


def timeline(portfolio: Portfolio, plan: Plan) -> list[str]:
    width = max(len(i.id) for i in portfolio.initiatives)
    months = range(1, portfolio.roadmap_months + 1)
    lines = [f"{'':{width}}  " + " ".join(f"{m:>2}" for m in months)]
    for name, slot in sorted(plan.slots.items(), key=lambda p: (p[1].start, p[0])):
        cells = []
        for m in months:
            live = "=" if m >= slot.launch else "#" if m >= slot.start else "."
            cells.append("x" if slot.stopped is not None and m >= slot.stopped else live)
        lines.append(f"{name:{width}}  " + " ".join(f"{c:>2}" for c in cells))
    used = " ".join(f"{load_in(portfolio, plan.slots, m):>2}" for m in months)
    lines.append(f"{'people':{width}}  {used}   of {portfolio.capacity}")
    return lines


def runbook_gaps(portfolio: Portfolio, plan: Plan) -> list[str]:
    """Something that goes live without a runbook is a gap, and so is one owner for everything."""
    gaps = []
    for name, slot in plan.slots.items():
        item = portfolio.initiative(name)
        if item.runbook is None and slot.stopped is None:
            gaps.append(f"{name} goes live in month {slot.launch} without a runbook")
    return gaps


def runbooks(portfolio: Portfolio, plan: Plan) -> str:
    lines = ["# Runbook index", "", "| Service | Who gets called | Alert | First action |"]
    lines.append("| --- | --- | --- | --- |")
    for name, slot in plan.slots.items():
        item = portfolio.initiative(name)
        if item.runbook and slot.stopped is None:
            book = item.runbook
            lines.append(f"| {item.name} | {item.run_owner} | {book.alert} | {book.first_action} |")
    lines += ["", *(f"Gap: {g}." for g in runbook_gaps(portfolio, plan))]
    return "\n".join(lines).rstrip() + "\n"


def roadmap(portfolio: Portfolio, plan: Plan) -> str:
    lines = [f"# Roadmap for {portfolio.roadmap_months} months", ""]
    lines += [
        "| Build | Live from | What | Build owner | Run owner |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, slot in sorted(plan.slots.items(), key=lambda p: (p[1].start, p[0])):
        item = portfolio.initiative(name)
        live = f"month {slot.launch}"
        if slot.stopped is not None:
            live += f", stopped month {slot.stopped}"
        span = f"months {slot.start} to {slot.launch - 1}"
        lines.append(f"| {span} | {live} | {item.name} | {item.build_owner} | {item.run_owner} |")
    lines += ["", "Not on the roadmap:", ""]
    lines += [f"- {portfolio.initiative(n).name}: {why}." for n, why in plan.left_out.items()]
    return "\n".join(lines) + "\n"


def rfc(portfolio: Portfolio, plan: Plan, decisions: Sequence[Decision] = ()) -> str:
    judged = judge(portfolio)
    a = portfolio.appetite
    lines = [f"# RFC: AI portfolio for {portfolio.company}", "", "Status: proposed", ""]
    lines += ["## Diagnosis", "", portfolio.diagnosis, "", "## Forecast", ""]
    lines += ["Simulated from the ranges in the portfolio file, in thousands.", ""]
    lines += ["| Initiative | p10 | p50 | p90 | Chance above zero | Risk committee |"]
    lines += ["| --- | --- | --- | --- | --- | --- |"]
    for name, (f, verdict) in judged.items():
        numbers = f"{f.p10:,.0f} | {f.p50:,.0f} | {f.p90:,.0f} | {f.chance:.0%}"
        lines.append(f"| {portfolio.initiative(name).name} | {numbers} | {verdict.decision} |")
    lines += ["", "## Risk appetite", ""]
    lines += [
        f"At most {a.expected_loss:,.0f} expected loss per risk and year, and at most "
        f"{a.severe_chance:.0%} chance a year of one event above {a.severe_damage:,.0f}."
    ]
    lines += ["", "Controls that must exist before launch:", ""]
    for name, (_, verdict) in judged.items():
        lines += [f"- {name}: {c.name} ({c.owner})" for c in verdict.required]
    lines += ["", "## Rules agreed in advance", ""]
    lines += [f"- Start only with a {portfolio.start_floor:.0%} chance of a positive result."]
    lines += [f"- Stop when carrying on has less than a {portfolio.stop_floor:.0%} chance to pay."]
    if decisions:
        lines += ["", "## What the evidence changed", ""]
        for d in decisions:
            change = f"from {d.before.chance:.0%} to {d.after.chance:.0%}"
            lines.append(
                f"- {d.initiative}: {d.action}. Chance that carrying on pays went {change}."
            )
    return "\n".join([*lines, "", roadmap(portfolio, plan).replace("# ", "## ", 1)])
