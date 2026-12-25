"""Thirty simulated days with real people's habits as assumptions, then a decision with a range.

Simulated: people, times, trust. Taken from the evaluation run: how often a draft is right.
"""

import random
from collections import Counter
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from .assistant import Gate, Outcome
from .discovery import FIXTURES, Strict, read_json

DAYS, LAST_DAYS, BASELINE_DAYS, TICKETS_A_DAY = 30, 5, 10, 10
EFFECT: dict[Outcome, float] = {"right": 0.55, "wrong": 1.25, "unsure": 1.05}


class Scenario(Strict):
    about: str
    first_trust: float  # Chance that somebody uses the assistant on day one.
    trust_gain: float  # Added after a good draft.
    trust_loss: float  # Removed after a bad one.
    season: float  # Pilot tickets take this share of the baseline time, for everybody.
    running_cost: int  # Euros a month.


class Agreement(Strict):
    """Signed before the pilot. The decision rules can't change after the results are in."""

    signed_by: list[str]
    targets: dict[str, float]
    min_adoption: float
    monthly_tickets: int
    hourly_rate: int
    max_extensions: int


class PilotResult(BaseModel):
    adoption: list[float]
    before_after: float  # Minutes saved per ticket, the naive way.
    saved: tuple[float, float, float]  # Low, middle, high, compared with the control group.
    net_euros: tuple[int, int, int]


class Verdict(BaseModel):
    decision: Literal["go", "extend", "no-go"]
    reasons: list[str]


def load_agreement(folder: Path = FIXTURES) -> tuple[Agreement, str]:
    """Return the agreement and its fingerprint. Refuse a version that nobody signed."""
    raw = (folder / "agreement.json").read_bytes()
    fingerprint = sha256(raw).hexdigest()
    if fingerprint != (folder / "agreement.signed").read_text().strip():
        raise ValueError("the agreement was changed after signing")
    return Agreement.model_validate_json(raw), fingerprint[:12]


def scenarios() -> dict[str, Scenario]:
    return {k: Scenario.model_validate(v) for k, v in read_json("scenarios.json").items()}


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def simulate(
    scenario: Scenario, outcomes: list[Outcome], agreement: Agreement, seed: int = 7, team: int = 12
) -> PilotResult:
    """Run a pilot group and a control group of the same size through the same days."""
    rng = random.Random(seed)
    changes: dict[bool, list[float]] = {True: [], False: []}  # Per person, baseline minus pilot.
    used = [0] * DAYS
    for person in range(2 * team):
        pilot = person < team
        pace = rng.uniform(6.0, 10.0)  # Minutes per ticket. People differ more than tickets.
        trust = scenario.first_trust
        baseline = [pace * rng.uniform(0.5, 1.5) for _ in range(BASELINE_DAYS * TICKETS_A_DAY)]
        times = []
        for day in range(DAYS):
            for _ in range(TICKETS_A_DAY):
                minutes = pace * scenario.season * rng.uniform(0.5, 1.5)
                if pilot and rng.random() < trust:
                    outcome = rng.choice(outcomes)
                    minutes *= EFFECT[outcome]
                    change = scenario.trust_gain if outcome == "right" else -scenario.trust_loss
                    trust = min(0.95, max(0.02, trust + change))
                    used[day] += 1
                times.append(minutes)
        changes[pilot].append(mean(baseline) - mean(times))
    # Resample people, not tickets: one person's tickets are alike, so they aren't extra evidence.
    draws = sorted(
        mean(rng.choices(changes[True], k=team)) - mean(rng.choices(changes[False], k=team))
        for _ in range(2000)
    )
    middle = mean(changes[True]) - mean(changes[False])
    saved = (draws[50], middle, draws[1949])
    per_minute = agreement.monthly_tickets * agreement.hourly_rate / 60
    low, mid, high = (round(s * per_minute - scenario.running_cost) for s in saved)
    return PilotResult(
        adoption=[round(u / (team * TICKETS_A_DAY), 3) for u in used],
        before_after=mean(changes[True]), saved=saved, net_euros=(low, mid, high),
    )  # fmt: skip


def decide(
    result: PilotResult, gates: list[Gate], agreement: Agreement, extensions: int = 0
) -> Verdict:
    """Apply the signed rules in order: stop for harm, stop for certain loss, then ask for more."""
    failed = [f"{g.name}: {g.detail}" for g in gates if g.verdict == "fail"]
    low, _, high = result.net_euros
    if failed:
        return Verdict(decision="no-go", reasons=failed)
    if high <= 0:
        reason = f"even the best case loses {-high:,} euros a month"
        return Verdict(decision="no-go", reasons=[reason])
    open_points = [f"{g.name}: {g.detail}" for g in gates if g.verdict == "undecided"]
    if low <= 0:
        open_points.append(f"the monthly result could be {low:,} or {high:,} euros")
    adoption = mean(result.adoption[-LAST_DAYS:])
    if adoption < agreement.min_adoption:
        open_points.append(
            f"used for {adoption:.0%} of tickets at the end, {agreement.min_adoption:.0%} agreed"
        )
    if not open_points:
        reason = f"{low:,} to {high:,} euros a month, used for {adoption:.0%} of tickets"
        return Verdict(decision="go", reasons=[reason])
    if extensions >= agreement.max_extensions:
        return Verdict(decision="no-go", reasons=["no extension left", *open_points])
    return Verdict(decision="extend", reasons=open_points)


def rehearse(
    scenario: Scenario, outcomes: list[Outcome], gates: list[Gate], agreement: Agreement,
    times: int, team: int = 12,
) -> Counter[str]:  # fmt: skip
    """Run the same pilot with other people and other days. How often would we decide the same?"""
    results = (simulate(scenario, outcomes, agreement, seed, team) for seed in range(times))
    return Counter(decide(r, gates, agreement).decision for r in results)
