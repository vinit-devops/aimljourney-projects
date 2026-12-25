"""Find gaps in an RFC by following its references and doing its arithmetic.

No rule looks for forbidden words. "Fast" is fine if a metric, a limit and a test stand behind it,
and a sentence without any suspicious word is still refused if nothing does.
"""

import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from .contracts import Alternative, Node, Requirement, Rfc


@dataclass(frozen=True)
class Problem:
    rule: str
    where: str
    message: str


Rule = Callable[[Rfc], Iterator[Problem]]


def meets(value: float, op: str, target: float) -> bool:
    return value <= target if op == "<=" else value >= target


def show(value: float, unit: str = "") -> str:
    if unit == "share":
        return f"{round(value * 100, 2):g}%"
    return f"{value:g}{' s' if unit == 'seconds' else ''}"


def limits(rfc: Rfc) -> Iterator[tuple[Requirement, str, str, float]]:
    """Requirements that can be checked: metric, operator and target are all there."""
    for r in rfc.requirements:
        if r.metric and r.op and r.target is not None:
            yield r, r.metric, r.op, r.target


def unmeasurable(rfc: Rfc) -> Iterator[Problem]:
    known = {m.id: m for m in rfc.metrics}
    for r in rfc.requirements:
        gaps = [n for n in ("metric", "op", "target") if getattr(r, n) is None]
        if gaps:
            yield Problem("unmeasurable", r.id, f"'{r.text}' has no {', '.join(gaps)}")
        elif r.metric not in known:
            yield Problem("unmeasurable", r.id, f"metric {r.metric} is not defined anywhere")
        elif not known[r.metric].measured_by:
            yield Problem("unmeasurable", r.id, f"nobody says where {r.metric} comes from")


def impossible(rfc: Rfc) -> Iterator[Problem]:
    """Targets outside the unit, and shares that the sample is too small to show."""
    units = {m.id: m.unit for m in rfc.metrics}
    for r, metric, op, target in limits(rfc):
        if units.get(metric) != "share":
            continue
        if not 0 <= target <= 1:
            yield Problem("impossible", r.id, f"a share can't be {target:g}, use 0 to 1")
            continue
        slack = 1 - target if op == ">=" else target
        if r.sample is None:
            yield Problem("impossible", r.id, "a share needs a sample size")
        elif 0 < slack < 1 / r.sample - 1e-9:
            need = math.ceil(1 / slack - 1e-9)
            step = show(1 / r.sample, "share")
            message = f"one case in {r.sample} is already {step}, so {show(target, 'share')} "
            yield Problem("impossible", r.id, message + f"needs at least {need} cases")


def text_mismatch(rfc: Rfc) -> Iterator[Problem]:
    """People read the sentence and the program reads the target. They must agree."""
    units = {m.id: m.unit for m in rfc.metrics}
    for r, metric, _, target in limits(rfc):
        unit = units.get(metric)
        numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", r.text)]
        shown = target * 100 if unit == "share" else target
        if numbers and not any(math.isclose(n, shown) for n in numbers):
            yield Problem(
                "mismatch", r.id, f"'{r.text}' but the target is {show(target, unit or '')}"
            )


def conflicts(rfc: Rfc) -> Iterator[Problem]:
    low: dict[str, tuple[float, str]] = {}
    high: dict[str, tuple[float, str]] = {}
    for r, metric, op, target in limits(rfc):
        side, better = (low, max) if op == ">=" else (high, min)
        side[metric] = better(side.get(metric, (target, r.id)), (target, r.id))
    for metric in low.keys() & high.keys():
        if low[metric][0] > high[metric][0]:
            a, b = low[metric], high[metric]
            text = f"{metric} must be at least {a[0]:g} and at most {b[0]:g}"
            yield Problem("conflict", f"{a[1]}, {b[1]}", text)
    for group in rfc.parts_of_one:
        floors = [low[m] for m in group if m in low]
        if (total := sum(v for v, _ in floors)) > 1 + 1e-9:
            where = ", ".join(name for _, name in floors)
            text = f"{' + '.join(m for m in group if m in low)} would need {total:.0%} of all cases"
            yield Problem("conflict", where, text)


def untraced(rfc: Rfc) -> Iterator[Problem]:
    constraints = {c.id: c.text for p in rfc.personas for c in p.constraints}
    reasons = set(constraints) | {r.id for r in rfc.risks}
    used = {s for r in rfc.requirements for s in r.serves}
    for r in rfc.requirements:
        if not r.serves:
            yield Problem("untraced", r.id, "no persona or risk needs this")
        for missing in sorted(set(r.serves) - reasons):
            yield Problem("untraced", r.id, f"serves {missing}, which doesn't exist")
    for persona in rfc.personas:
        if not persona.constraints:
            yield Problem("untraced", persona.id, f"{persona.name} changes nothing in this design")
    for name, text in constraints.items():
        if name not in used:
            yield Problem("untraced", name, f"'{text}' led to no requirement")


def untested(rfc: Rfc) -> Iterator[Problem]:
    wanted = {r.id: (metric, op, target) for r, metric, op, target in limits(rfc)}
    tested = set()
    for test in rfc.acceptance:
        if test.requirement not in {r.id for r in rfc.requirements}:
            yield Problem("untested", test.id, f"tests {test.requirement}, which doesn't exist")
            continue
        tested.add(test.requirement)
        if test.requirement not in wanted:
            continue
        metric, op, target = wanted[test.requirement]
        if (test.metric, test.op) != (metric, op):
            text = f"{test.requirement} is about {metric}, the test looks at {test.metric}"
            yield Problem("untested", test.id, text)
        elif test.target != target and meets(test.target, op, target) is False:
            text = f"passes at {test.target:g} although {test.requirement} asks for {target:g}"
            yield Problem("untested", test.id, text)
    for r in rfc.requirements:
        if r.id not in tested:
            yield Problem("untested", r.id, "no acceptance test")


def missed(rfc: Rfc, option: Alternative) -> list[str]:
    return [
        r.id
        for r, metric, op, target in limits(rfc)
        if metric in option.estimates and not meets(option.estimates[metric], op, target)
    ]


def alternatives(rfc: Rfc) -> Iterator[Problem]:
    chosen = [a for a in rfc.alternatives if a.name == rfc.chosen]
    others = [a for a in rfc.alternatives if a.name != rfc.chosen]
    if not chosen:
        yield Problem("alternatives", rfc.chosen, "the chosen option is not described")
    for option in chosen:
        if broken := missed(rfc, option):
            yield Problem("alternatives", option.name, f"chosen, but misses {', '.join(broken)}")
    if len(others) < 2:
        yield Problem("alternatives", "RFC", f"{len(others)} rejected option(s), at least 2 needed")
    for option in others:
        broken = missed(rfc, option)
        if not option.estimates:
            yield Problem("alternatives", option.name, "no estimates, so nobody can check it")
        elif option.fails not in broken:
            really = ", ".join(broken) or "nothing"
            text = f"rejected for {option.fails}, its estimates miss {really}"
            yield Problem("alternatives", option.name, text)


def risks(rfc: Rfc) -> Iterator[Problem]:
    known = {m.id for m in rfc.metrics}
    for r in rfc.risks:
        gaps = [n for n in ("owner", "response", "signal") if not getattr(r, n)]
        if gaps:
            yield Problem("risk", r.id, f"'{r.event}' has no {', '.join(gaps)}")
        elif r.signal not in known:
            yield Problem("risk", r.id, f"signal {r.signal} is not a defined metric")
    if not rfc.way_back:
        yield Problem("risk", "RFC", "no way back if the launch goes wrong")


def success(rfc: Rfc) -> Iterator[Problem]:
    """The tree's arithmetic must hold, and something must stop the goal from being gamed."""

    def walk(node: Node) -> Iterator[Problem]:
        if node.children:
            product = math.prod(c.baseline for c in node.children)
            if not math.isclose(product, node.baseline, rel_tol=0.02):
                text = f"its parts multiply to {product:g}, the baseline says {node.baseline:g}"
                yield Problem("success", node.name, text)
            for child in node.children:
                yield from walk(child)

    if not rfc.goal.children:
        yield Problem("success", rfc.goal.name, "nothing below it that a team could influence")
    yield from walk(rfc.goal)
    limited = {metric for _, metric, _, _ in limits(rfc)}
    if not rfc.guardrails:
        yield Problem("success", rfc.goal.name, "no guardrail, so it can rise while users lose")
    for guard in rfc.guardrails:
        if guard.metric not in limited:
            yield Problem("success", guard.metric, "a guardrail without a limit guards nothing")


RULES: list[Rule] = [
    unmeasurable,
    impossible,
    text_mismatch,
    conflicts,
    untraced,
    untested,
    alternatives,
    risks,
    success,
]


def lint(rfc: Rfc) -> list[Problem]:
    return [problem for rule in RULES for problem in rule(rfc)]
