"""Score an answer by checking its claims against the case, not by looking for words.

Every check recomputes something: a number, a requirement result, a dependency order. The
prose fields are printed back for a human reader and never scored.
"""

from collections.abc import Callable
from dataclasses import dataclass

from .contracts import Answer, Case, Estimates, Option
from .estimate import estimate, failures, monthly_cost, tipping_point
from .governance import APPROVERS, tier
from .migrate import plan_problems

PASS_MARK = 0.75
BUZZWORDS = (
    "scalable rag vector agent guardrail observability fallback latency governance kubernetes "
    "resilient evaluation canary rollback multi-region cache tco slo"
).split()


@dataclass(frozen=True)
class Finding:
    check: str
    score: int  # 0 wrong, 1 partly right, 2 right
    evidence: str  # the field in the answer file this is about
    feedback: str


def grade(problems: list[str], total: int) -> int:
    return 2 if not problems else 1 if len(problems) * 2 <= total else 0


def explain_gap(field: str, given: float, truth: float, case: Case) -> str:
    """Name the usual slip when the ratio gives it away."""
    text = f"{field} is {given:,.4g}, the case gives {truth:,.4g}"
    ratio = given / truth if truth else 0
    slips = {
        1 / case.load.peak_factor: "that is the average, not the peak",
        1000: "a factor of 1,000, check the units",
        1 / 1000: "a factor of 1,000, check the units",
        1 / 30: "that is one day, not one month",
    }
    for size, reason in slips.items():
        if size != 1 and abs(ratio / size - 1) < 0.05:
            return f"{text}: {reason}"
    return text


def review_estimates(case: Case, answer: Answer, option: Option) -> Finding:
    truth = estimate(case.load, option)
    problems = []
    for field in Estimates.model_fields:
        given, real = getattr(answer.estimates, field), getattr(truth, field)
        if abs(given - real) > 0.25 * real:
            problems.append(explain_gap(field, given, real, case))
    text = "; ".join(problems) or "all five numbers are within 25%"
    score = grade(problems, len(Estimates.model_fields))
    return Finding("Estimates", score, "estimates", text)


def review_choice(case: Case, answer: Answer, option: Option) -> Finding:
    broken = failures(case, option)
    text = "; ".join(
        f"{option.name} misses {r.requirement}: {r.metric} {r.actual:,.4g}, "
        f"needs {r.op} {r.limit:,g}"
        for r in broken
    )
    return Finding("Choice", 0 if broken else 2, "chosen", text or "meets every requirement")


def review_claims(case: Case, answer: Answer, option: Option) -> Finding:
    serves = {c.name: set(c.serves) for c in option.components}
    problems, covered = [], set()
    for claim in answer.claims:
        if claim.component not in serves:
            problems.append(f"{claim.component} is not part of {option.name}")
        elif claim.requirement not in serves[claim.component]:
            problems.append(f"{claim.component} does nothing for {claim.requirement}")
        else:
            covered.add(claim.requirement)
    wanted = {r for names in serves.values() for r in names}
    problems += [f"nothing explains how {r} is met" for r in sorted(wanted - covered)]
    text = "; ".join(problems) or "every requirement points at a component that serves it"
    return Finding("Traceability", grade(problems, len(wanted)), "claims", text)


def review_rejections(case: Case, answer: Answer, option: Option) -> Finding:
    others = {o.name: o for o in case.options if o.name != option.name}
    problems, explained = [], set()
    for rejection in answer.rejected:
        other = others.get(rejection.option)
        if other is None:
            problems.append(f"{rejection.option} is not an alternative here")
            continue
        explained.add(other.name)
        really = [r.requirement for r in failures(case, other)]
        if rejection.fails in really:
            continue
        if not really and rejection.fails == "cost":
            if monthly_cost(case.load, other) > monthly_cost(case.load, option):
                continue
        reason = f"it fails {', '.join(really)}" if really else "it passes everything"
        problems.append(f"{other.name} does not fail {rejection.fails}; {reason}")
    problems += [f"no reason given against {n}" for n in others if n not in explained]
    text = "; ".join(problems) or "each rejection cites a requirement that option really fails"
    return Finding("Alternatives", grade(problems, len(others)), "rejected", text)


def review_failures(case: Case, answer: Answer, option: Option) -> Finding:
    parts = {c.name for c in option.components}
    problems, sound = [], set()
    for f in answer.failures:
        if f.component not in parts:
            problems.append(f"{f.component} cannot fail, it is not in the design")
        elif f.component in f.fallback_uses:
            problems.append(f"the fallback for {f.component} needs {f.component} to be working")
        elif f.threshold is None:
            problems.append(f"{f.component}: '{f.signal}' has no threshold, so no alert can use it")
        else:
            sound.add(f.component)
    if len(sound) < 2:
        problems.append(f"{len(sound)} usable failure plans, at least 2 components needed")
    text = "; ".join(problems) or "each has a signal, a threshold and an independent fallback"
    return Finding("Failure plans", grade(problems, len(answer.failures)), "failures", text)


def review_waves(case: Case, answer: Answer, option: Option) -> Finding:
    problems = plan_problems(case.systems, case.wave_capacity, answer.waves)
    text = "; ".join(problems) or "order, capacity and pilot size all hold"
    return Finding("Migration", grade(problems, len(case.systems)), "waves", text)


def review_governance(case: Case, answer: Answer, option: Option) -> Finding:
    level = tier(case.governance_facts)
    given = answer.governance
    right = (given.tier == level) + (given.approver == APPROVERS[level])
    text = f"facts {', '.join(case.governance_facts)} make tier {level}, {APPROVERS[level]} decides"
    return Finding("Governance", right, "governance", text)


def review_trigger(case: Case, answer: Answer, option: Option) -> Finding:
    """A useful trigger fires before the design breaks, but not long before."""
    trigger = answer.reopen_when
    limit = tipping_point(case, option, trigger.field)
    now = float(getattr(case.load, trigger.field))
    if failures(case, option):
        text, score = f"{option.name} already fails today, so no future trigger can help", 0
    elif limit is None:
        text, score = f"{option.name} survives 100 times today's {trigger.field}", 0
    elif trigger.value <= now:
        text, score = f"{trigger.field} is already {now:,.0f}, so this fires today", 0
    else:
        text = f"{option.name} breaks at {trigger.field} {limit:,.0f}, "
        text += f"the trigger is {trigger.value:,.0f}"
        score = 0 if trigger.value > limit else 2 if trigger.value >= 0.6 * limit else 1
        text += {0: ": it fires too late", 1: ": very early", 2: ": it leaves time to act"}[score]
    return Finding("Reopen trigger", score, "reopen_when", text)


CHECKS: list[Callable[[Case, Answer, Option], Finding]] = [
    review_estimates,
    review_choice,
    review_claims,
    review_rejections,
    review_failures,
    review_waves,
    review_governance,
    review_trigger,
]


def review(case: Case, answer: Answer) -> list[Finding]:
    if answer.case != case.id:
        raise ValueError(f"this answer is for {answer.case}, not {case.id}")
    option = case.option(answer.chosen)
    if option is None:
        names = ", ".join(o.name for o in case.options)
        raise ValueError(f"unknown option {answer.chosen!r}, choose from: {names}")
    return [check(case, answer, option) for check in CHECKS]


def share(findings: list[Finding]) -> float:
    return sum(f.score for f in findings) / (2 * len(findings))


def buzzword_score(answer: Answer) -> int:
    """The scorer this project argues against, kept so you can compare."""
    text = answer.model_dump_json().lower()
    return sum(word in text for word in BUZZWORDS)
