"""Render the decision as documents people can review: an ADR and a C4 container diagram."""

from .contracts import Brief, Decision, PatternName
from .patterns import PATTERNS, Pattern


def _pattern(name: PatternName) -> Pattern:
    return next(p for p in PATTERNS if p.name == name)


def adr(brief: Brief, decision: Decision) -> str:
    """An architecture decision record. Rejected options stay in, with the reason."""
    chosen = _pattern(decision.chosen).title if decision.chosen else "No option accepted"
    lines = [
        f"# ADR 1: Architecture for the {brief.product.lower()}",
        "",
        "Status: proposed",
        "",
        "## Context",
        "",
        f"{brief.business_goal}. Expected load: {brief.monthly_questions:,} questions a month.",
        "",
        "## Decision",
        "",
        f"{chosen}. {decision.reason}",
        "",
        "## Options considered",
        "",
    ]
    for e in decision.evaluations:
        title = _pattern(e.measurement.pattern).title
        misses = [
            f"{r.requirement.lower()} is {r.actual}, target {r.target}"
            for r in e.requirements
            if not r.passed
        ]
        lines.append(f"- {title}: " + ("; ".join(misses) if misses else "meets every requirement"))
    lines += [
        "",
        "## Consequences",
        "",
        "- The numbers come from planning assumptions. Measure them in a pilot before launch.",
        "- Review this record when scope, prices or the latency target changes.",
    ]
    return "\n".join(lines) + "\n"


def c4_container(brief: Brief, name: PatternName) -> str:
    """Mermaid source for a container view: a person, our containers and what we depend on."""
    pattern = _pattern(name)
    lines = [
        "flowchart LR",
        '  customer(["Customer"])',
        f'  subgraph system["{brief.product}"]',
    ]
    external = "Managed model"
    ids: dict[str, str] = {}
    for component in pattern.components:
        ids[component] = component.lower().replace(" ", "_")
        if component != external:
            lines.append(f'    {ids[component]}["{component}"]')
    lines += ["  end", f'  {ids[external]}[/"{external} (external)"/]']
    lines.append(f"  customer --> {ids['Web app']}")
    if "Agent loop" in ids:
        lines += [
            f"  {ids['Web app']} --> {ids['Agent loop']}",
            f"  {ids['Agent loop']} --> {ids['Model gateway']}",
            f"  {ids['Agent loop']} --> {ids['Policy index']}",
            f"  {ids['Agent loop']} --> {ids['Order tools']}",
            f"  {ids['Agent loop']} --> {ids['Run store']}",
        ]
    else:
        lines.append(f"  {ids['Web app']} --> {ids['Model gateway']}")
        if "Policy index" in ids:
            lines.append(f"  {ids['Web app']} --> {ids['Policy index']}")
    if "Ingestion job" in ids:
        lines.append(f"  {ids['Ingestion job']} --> {ids['Policy index']}")
    lines.append(f"  {ids['Model gateway']} --> {ids[external]}")
    return "\n".join(lines) + "\n"
