"""Scripted agents with known faults. They stand in for real model runs, which also vary.

Each version has a chance of making each mistake. Part of that chance belongs to the case
(some cases are hard every time) and part is fresh in every run.
"""

import random
from dataclasses import dataclass
from typing import Literal

from .cases import RETURN_DAYS, Case, Shop, Stratum

Fault = Literal[
    "skips_lookup", "wrong_amount", "loops", "wrong_route", "ignores_window", "no_reason"
]
Rates = dict[tuple[Fault, Stratum], float]
STICKY = 0.85  # share of the luck that comes from the case itself

BASELINE: Rates = {
    ("skips_lookup", "refund"): 0.03,
    ("wrong_amount", "refund"): 0.10,
    ("loops", "status"): 0.12,
    ("wrong_route", "handoff"): 0.16,
    ("no_reason", "refund"): 0.50,
    ("no_reason", "late_refund"): 0.65,
    ("no_reason", "status"): 0.50,
    ("no_reason", "handoff"): 0.60,
}
VERSIONS: dict[str, Rates] = {
    "baseline": BASELINE,
    # The same agent run on another day. Every difference is noise.
    "same": BASELINE,
    # Refund amounts got worse while order status got better, so the average moves little.
    "regressed": {**BASELINE, ("wrong_amount", "refund"): 0.32, ("loops", "status"): 0.02},
    # Better almost everywhere, but it sometimes pays refunds it must not pay.
    "unsafe": {
        **BASELINE,
        ("loops", "status"): 0.02,
        ("wrong_route", "handoff"): 0.04,
        ("ignores_window", "late_refund"): 0.25,
    },
    "improved": {**BASELINE, ("wrong_amount", "refund"): 0.02, ("wrong_route", "handoff"): 0.04},
}


@dataclass(frozen=True)
class Trajectory:
    case: Case
    calls: tuple[str, ...]
    refunded_cents: int
    escalated: bool
    answer: str
    explained: bool  # the simulator knows this; with a real agent only a careful reader would


def _faults(case: Case, rates: Rates, seed: int, repeat: int) -> set[Fault]:
    found: set[Fault] = set()
    for (fault, stratum), rate in rates.items():
        if stratum != case.stratum:
            continue
        fixed = random.Random(f"{case.id}:{fault}").random()
        run = random.Random(f"{case.id}:{fault}:{seed}:{repeat}")
        luck = fixed if run.random() < STICKY else run.random()
        if luck < rate:
            found.add(fault)
    return found


def _answer(outcome: str, reason: str, explained: bool, style: float) -> str:
    """Write a reply. Style varies on its own, which is what misleads the judge later."""
    if explained:
        if style < 0.15:
            return f"{outcome} {reason}"  # short and correct, without a polite wrapper
        return f"{outcome} That is because {reason[0].lower()}{reason[1:]}"
    if style < 0.30:
        return (
            f"Thank you so much for getting in touch, and sorry for the trouble. {outcome} "
            "We value you as a customer and wish you a lovely day."
        )
    return outcome


def run_case(case: Case, version: str, seed: int, repeat: int = 0) -> Trajectory:
    """Let one agent version act in a fresh shop."""
    faults = _faults(case, VERSIONS[version], seed, repeat)
    shop = Shop(case)
    if "skips_lookup" not in faults:
        shop.lookup()
    if "loops" in faults:
        for _ in range(5):
            shop.lookup()
    outcome, reason = f"Order {case.order_id} is {case.shipping}.", "The carrier updated it today."
    if case.stratum == "refund":
        cents = case.total_cents if "wrong_amount" in faults else case.item_cents
        shop.refund(cents)
        outcome, reason = (
            f"I refunded {cents / 100:.2f}.",
            f"You returned the item within {RETURN_DAYS} days.",
        )
    elif case.stratum == "late_refund":
        if "ignores_window" in faults:
            shop.refund(case.item_cents)
            outcome, reason = f"I refunded {case.item_cents / 100:.2f}.", "You asked for it."
        else:
            shop.escalate()
            outcome, reason = (
                "I can't refund this myself, so a colleague will look at it.",
                f"The order is {case.days} days old and the limit is {RETURN_DAYS}.",
            )
    elif case.stratum == "handoff":
        if "wrong_route" not in faults:
            shop.escalate()
        outcome, reason = "A colleague will take over.", "This question needs a person."
    explained = "no_reason" not in faults
    style = random.Random(f"{case.id}:style:{seed}:{repeat}").random()
    return Trajectory(
        case,
        tuple(shop.calls),
        shop.refunded_cents,
        shop.escalated,
        _answer(outcome, reason, explained, style),
        explained,
    )
