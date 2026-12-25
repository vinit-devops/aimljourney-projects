"""Decide who may approve a system, and notice when an approval no longer holds."""

from dataclasses import dataclass

POINTS = {
    "affects_people": 4,  # hiring, credit, health or education outcomes
    "acts_alone": 2,
    "hard_to_undo": 2,
    "public_output": 1,
    "personal_data": 1,
}
APPROVERS = {1: "team", 2: "department head", 3: "AI board"}
CONTROLS = {
    1: {"register entry"},
    2: {"register entry", "evaluation", "named owner", "way back"},
    3: {
        "register entry",
        "evaluation",
        "named owner",
        "way back",
        "impact assessment",
        "human oversight",
    },
}
REVIEW_DAYS = {1: 365, 2: 180, 3: 90}


@dataclass(frozen=True)
class Approval:
    facts: frozenset[str]
    approver: str
    controls: frozenset[str]
    decided_day: int


def tier(facts: set[str] | frozenset[str] | list[str]) -> int:
    if unknown := set(facts) - set(POINTS):
        raise ValueError(f"unknown facts: {', '.join(sorted(unknown))}")
    if "affects_people" in facts:
        return 3
    points = sum(POINTS[f] for f in set(facts))
    return 3 if points >= 5 else 2 if points >= 2 else 1


def approval_problems(approval: Approval, facts_now: set[str], today: int) -> list[str]:
    """An approval covers the facts it was given, for a limited time. Nothing else."""
    level = tier(facts_now)
    problems = []
    if added := facts_now - approval.facts:
        problems.append(f"new since approval: {', '.join(sorted(added))}")
    if approval.approver != APPROVERS[level]:
        problems.append(f"tier {level} needs {APPROVERS[level]}, not {approval.approver}")
    if gaps := CONTROLS[level] - approval.controls:
        problems.append(f"missing controls: {', '.join(sorted(gaps))}")
    if (age := today - approval.decided_day) > REVIEW_DAYS[level]:
        problems.append(f"approved {age} days ago, tier {level} expires at {REVIEW_DAYS[level]}")
    return problems
