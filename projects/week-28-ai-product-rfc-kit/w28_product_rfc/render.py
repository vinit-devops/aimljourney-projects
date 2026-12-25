"""Write the RFC people read, from the same data the checks use."""

from collections.abc import Sequence

from .acceptance import Outcome
from .contracts import Node, Rfc
from .lint import missed, show


def tree(node: Node, depth: int = 0) -> list[str]:
    line = f"{'  ' * depth}- {node.name}: {node.baseline:g} today"
    return [line, *(row for child in node.children for row in tree(child, depth + 1))]


def table(headings: list[str], rows: list[list[str]]) -> list[str]:
    lines = [headings, ["---"] * len(headings), *rows]
    return ["| " + " | ".join(row) + " |" for row in lines]


def render(rfc: Rfc, outcomes: Sequence[Outcome] = ()) -> str:
    units = {m.id: m.unit for m in rfc.metrics}
    results = {o.requirement: o for o in outcomes}
    lines = [f"# RFC: {rfc.title}", "", "## Problem", "", rfc.problem, "", "## Who it's for", ""]
    for p in rfc.personas:
        lines.append(f"- **{p.name}.** {p.situation}")
        lines += [f"  - {c.id}: {c.text}" for c in p.constraints]
    rows = []
    for r in rfc.requirements:
        unit = units.get(r.metric or "", "")
        limit = "none" if r.target is None else f"{r.metric} {r.op} {show(r.target, unit)}"
        o = results.get(r.id)
        now = "not run" if o is None or o.value is None else show(o.value, unit)
        rows.append([r.id, r.text, limit, ", ".join(r.serves), now])
    lines += ["", "## Requirements", ""]
    lines += table(["Id", "Requirement", "Limit", "Needed by", "Prototype"], rows)
    lines += ["", "## How each number is defined", ""]
    lines += [f"- `{m.id}`: {m.definition} Source: {m.measured_by}." for m in rfc.metrics]
    lines += ["", "## Options", ""]
    for a in rfc.alternatives:
        state = (
            "Chosen." if a.name == rfc.chosen else f"Rejected: misses {', '.join(missed(rfc, a))}."
        )
        lines.append(f"- **{a.name}.** {a.summary} {state}")
    lines += ["", "## Success", "", *tree(rfc.goal), "", "It must not come at the cost of:", ""]
    lines += [f"- `{g.metric}`: {g.because}" for g in rfc.guardrails]
    lines += ["", "## Risks", ""]
    rows = [[r.id, r.event, r.signal or "", r.response or "", r.owner or ""] for r in rfc.risks]
    lines += table(["Id", "What could happen", "Seen in", "Response", "Owner"], rows)
    lines += ["", "## Way back", "", rfc.way_back]
    return "\n".join(lines) + "\n"
