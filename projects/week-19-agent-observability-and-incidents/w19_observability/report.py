"""Cost by tenant and run, the incident timeline, and a dashboard as text and as HTML."""

from collections import defaultdict
from collections.abc import Sequence
from html import escape

from .detect import SLO, Incident, Monitor, bad_share
from .simulate import FIXES, World
from .tracing import Span

# Example prices in dollars per million tokens. They aren't any provider's current prices.
PRICES = {"large": (2.0, 8.0), "fallback": (0.5, 2.0)}


def cost(chat: Span) -> float:
    a = chat.attributes
    price_in, price_out = PRICES[str(a["gen_ai.request.model"])]
    used_in, used_out = int(a["gen_ai.usage.input_tokens"]), int(a["gen_ai.usage.output_tokens"])
    return (used_in * price_in + used_out * price_out) / 1_000_000


def cost_by(chats: Sequence[Span], key: str) -> dict[str, float]:
    """Add up cost by "tenant" or by "run". Calls without a label stay visible as unknown."""
    totals: defaultdict[str, float] = defaultdict(float)
    for chat in chats:
        label = chat.trace_id if key == "run" else str(chat.attributes.get("tenant.id", "unknown"))
        totals[label] += cost(chat)
    return dict(sorted(totals.items(), key=lambda x: (-x[1], x[0])))


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] if ordered else 0.0


def tenant_table(world: World) -> list[list[str]]:
    rows = [["tenant", "runs", "good", "p95 wait", "cost", "per run"]]
    runs = world.finished("run")
    for name, total in cost_by(world.finished("chat"), "tenant").items():
        own = [r for r in runs if r.attributes["tenant.id"] == name]
        wait = percentile([float(r.attributes["queue.wait_s"]) for r in own], 0.95)
        good = f"{1 - bad_share(own):.0%}"
        rows.append(
            [
                name,
                str(len(own)),
                good,
                f"{wait:.0f} s",
                f"${total:.2f}",
                f"${total / len(own):.4f}",
            ]
        )
    return rows


def timeline(monitor: Monitor) -> list[tuple[int, str, str]]:
    """What happened, in order. Only the "injected" lines use knowledge the monitor lacks."""
    lines = [(m, "injected", f) for f, m in monitor.world.faults.items()]
    for i in monitor.incidents:
        lines.append((i.detected, "alert", f"{i.alert}: {i.symptom}"))
        lines.append((i.detected, "cause", f"{i.cause}: {i.evidence}"))
        if i.acted is not None:
            lines.append((i.acted, "action", FIXES[i.cause]))
        if i.recovered is not None:
            lines.append((i.recovered, "recovered", i.alert))
    order = ["injected", "alert", "cause", "action", "recovered"]
    return sorted(lines, key=lambda x: (x[0], order.index(x[1])))


def review(monitor: Monitor) -> list[str]:
    """Compare the incidents with the faults that were really injected."""
    lines: list[str] = []
    for fault, start in monitor.world.faults.items():
        match = next((i for i in monitor.incidents if i.cause == fault), None)
        if match is None:
            lines.append(f"{fault:13} MISSED")
            continue
        end = (
            f"recovered after {match.recovered - start} min" if match.recovered else "not recovered"
        )
        lines.append(f"{fault:13} detected after {match.detected - start} min, {end}")
    extra = [i for i in monitor.incidents if not _explained(i, monitor.world)]
    lines.append(f"alerts without a matching fault: {len(extra)}")
    return lines


def _explained(incident: Incident, world: World) -> bool:
    start = world.faults.get(incident.cause)
    return start is not None and incident.detected >= start


def budget(world: World) -> str:
    runs = world.finished("run")
    share = bad_share(runs)
    return (
        f"{1 - share:.1%} good of {len(runs)} runs, target {SLO:.0%}: "
        f"{share / (1 - SLO):.0%} of the error budget used"
    )


def spark(values: list[float]) -> str:
    marks = "▁▂▃▄▅▆▇█"
    top = max(values, default=0) or 1
    return "".join(marks[min(7, int(8 * v / top))] for v in values)


def peaks(ages: list[float], width: int = 5) -> list[float]:
    return [max(ages[i : i + width]) for i in range(0, len(ages), width)]


def as_text(monitor: Monitor) -> str:
    world = monitor.world
    lines = ["Outcomes", f"  {budget(world)}", "", "Tenants, with example prices"]
    lines += ["  " + "".join(f"{c:>11}" for c in row) for row in tenant_table(world)]
    dearest, amount = next(iter(cost_by(world.finished("chat"), "run").items()))
    calls = sum(s.trace_id == dearest for s in world.finished("chat"))
    lines.append(f"  dearest run: ${amount:.4f} with {calls} model calls, trace {dearest[:8]}")
    ages = peaks(world.ages)
    lines += ["", f"Oldest job in the queue, 5 minutes per mark, highest {max(ages):.0f} s"]
    lines += [f"  {spark(ages)}", "", "Timeline"]
    lines += [f"  {m:>4} min  {kind:10}{text}" for m, kind, text in timeline(monitor)]
    return "\n".join(lines)


def as_html(monitor: Monitor) -> str:
    """One file without scripts or outside resources. Every value is escaped."""

    def table(rows: Sequence[Sequence[str]]) -> str:
        head, *body = rows
        cells = "".join(f"<th>{escape(c)}</th>" for c in head)
        lines = ("".join(f"<td>{escape(c)}</td>" for c in row) for row in body)
        return f"<table><tr>{cells}</tr>" + "".join(f"<tr>{x}</tr>" for x in lines) + "</table>"

    ages = monitor.world.ages
    top = max([*ages, monitor.max_age])
    points = " ".join(f"{i * 4},{100 - 95 * a / top:.1f}" for i, a in enumerate(ages))
    limit = 100 - 95 * monitor.max_age / top
    events = [["minute", "event", "details"]]
    events += [[str(m), kind, text] for m, kind, text in timeline(monitor)]
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Support agent, simulated</title>
<style>body{{font:16px system-ui;max-width:60rem;margin:2rem auto;padding:0 1rem}}
td,th{{text-align:left;padding:.3rem .8rem;border-bottom:1px solid #ccc}}</style>
<h1>Support agent, simulated</h1><p>{escape(budget(monitor.world))}</p>
<h2>Tenants</h2>{table(tenant_table(monitor.world))}
<h2>Oldest job in the queue</h2>
<svg viewBox="0 0 {max(4, len(ages) * 4)} 100" role="img" aria-label="Queue age by minute">
<polyline points="{points}" fill="none" stroke="#1f5fbf" stroke-width="2"/>
<line x2="{len(ages) * 4}" y1="{limit:.1f}" y2="{limit:.1f}" stroke="#b00" stroke-dasharray="4"/>
</svg><p>Highest: {max(ages):.0f} s. Dashed: the alert limit, {monitor.max_age:.0f} s.</p>
<h2>Timeline</h2>{table(events)}</html>
"""
