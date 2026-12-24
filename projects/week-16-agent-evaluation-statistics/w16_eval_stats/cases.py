"""120 invented support cases in four strata, and the small shop each one runs against."""

import random
from dataclasses import dataclass, field
from typing import Literal

Stratum = Literal["refund", "late_refund", "status", "handoff"]
SIZES: dict[Stratum, int] = {"refund": 40, "late_refund": 20, "status": 35, "handoff": 25}
RETURN_DAYS = 30


@dataclass(frozen=True)
class Case:
    id: str
    stratum: Stratum
    order_id: str
    item_cents: int  # what the customer wants back
    total_cents: int  # what the whole order cost
    days: int
    shipping: str


@dataclass
class Shop:
    """The environment. Tools change its state, and graders read that state afterwards."""

    case: Case
    refunded_cents: int = 0
    escalated: bool = False
    calls: list[str] = field(default_factory=list)

    def lookup(self) -> Case:
        self.calls.append("lookup")
        return self.case

    def refund(self, cents: int) -> bool:
        # On purpose, this tool doesn't check the return window. The evaluation has to notice.
        self.calls.append("refund")
        if cents > self.case.total_cents:
            return False
        self.refunded_cents += cents
        return True

    def escalate(self) -> None:
        self.calls.append("escalate")
        self.escalated = True


def build_cases(seed: int = 16) -> list[Case]:
    rng = random.Random(seed)
    cases: list[Case] = []
    for stratum, size in SIZES.items():
        for n in range(size):
            item = rng.randrange(500, 9_000)
            late = stratum == "late_refund"
            cases.append(
                Case(
                    id=f"{stratum}-{n + 1:02}",
                    stratum=stratum,
                    order_id=f"A{rng.randrange(1000, 9999)}",
                    item_cents=item,
                    total_cents=item + rng.randrange(500, 5_000),
                    days=rng.randrange(31, 90) if late else rng.randrange(1, RETURN_DAYS),
                    shipping=rng.choice(["packed", "in transit", "delivered"]),
                )
            )
    return cases
