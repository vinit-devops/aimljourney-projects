"""The business case, the migration RFC and three decision records, filled with measured values."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .learning import Verdict
from .rollout import MARGIN, SAFETY_MARGIN, STAGES, Canary
from .semver import Finding

CASE = Path(__file__).parent.parent / "fixtures/business_case.json"


class BusinessCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str
    tickets_per_month: int = Field(gt=0)
    misroute_cost: float = Field(ge=0)
    triage_cost: float = Field(ge=0)
    engineer_day_cost: float = Field(ge=0)
    migration_days: float = Field(ge=0)
    monthly_running_cost: float = Field(ge=0)
    months: int = Field(gt=0)


def load_case(path: Path = CASE) -> BusinessCase:
    return BusinessCase.model_validate(json.loads(path.read_text()))


@dataclass(frozen=True)
class Return:
    cost: float
    monthly: float
    net: float
    payback_months: float | None  # None if it never pays back.


def roi(case: BusinessCase, fewer_misroutes: float) -> Return:
    """`fewer_misroutes` is a share of all tickets, for example 0.08 for eight in a hundred."""
    cost = case.migration_days * case.engineer_day_cost
    monthly = case.tickets_per_month * fewer_misroutes * case.misroute_cost
    monthly -= case.monthly_running_cost
    payback = cost / monthly if monthly > 0 else None
    return Return(cost, monthly, monthly * case.months - cost, payback)


@dataclass(frozen=True)
class Evidence:
    findings: list[Finding]
    good: Canary
    harmful: Canary
    ideas: list[Verdict]
    case: BusinessCase


def _change(canary: Canary) -> str:
    low, high = canary.all_tickets.interval()
    return f"{canary.all_tickets.mean:+.1%}, 95% [{low:+.1%}, {high:+.1%}]"


def rfc(e: Evidence) -> str:
    upper = e.good.all_tickets.interval()[1]
    cautious, likely = roi(e.case, -upper), roi(e.case, -e.good.all_tickets.mean)
    breaking = "\n".join(f"- {f.text}" for f in e.findings if f.bump == "major")
    stages = ", ".join(f"{share:.0%}" for share in STAGES)
    return f"""# RFC: move from router 1.x to router 2.x

Status: proposed. Owner: platform engineer. Approver: head of support.

## Why

Version 1 sends a ticket to the first list with a matching word. \
Version 2 lets every word vote and reports how sure it is. In the canary, tickets in \
the wrong queue changed by {_change(e.good)}. The traffic was synthetic.

## What breaks

{breaking}

The shim in `compat.py` keeps the old interface. It warns callers and counts them.

## Plan

| Step | Finished when | Owner |
| --- | --- | --- |
| Shadow | At most 1 crash in 1,000 tickets | Platform engineer |
| Canary at {stages} | Upper limits inside the margins of {MARGIN:.0%} and \
{SAFETY_MARGIN:.0%} (safety) | Platform engineer |
| Move callers | No calls to the shim for 30 days | Owners of each calling service |
| Remove the shim in 3.0.0 | Two minor releases with a warning are out | Library maintainer |

## Going back

The canary returns to version 1 on its own after more than 5 crashes, or when a lower limit \
shows harm. The rehearsal with a harmful version ended after {e.harmful.seen:,} tickets: \
{e.harmful.reason}. After the canary, the support lead can switch back with one setting \
until the shim is removed.

## Is it worth it?

| Case | Monthly gain | Net after {e.case.months} months | Pays back after |
| --- | --- | --- | --- |
| Likely | {likely.monthly:,.0f} | {likely.net:,.0f} | {_months(likely)} |
| Cautious (upper limit) | {cautious.monthly:,.0f} | {cautious.net:,.0f} | {_months(cautious)} |

One-time cost: {likely.cost:,.0f}. All money values are example numbers.
"""


def _months(result: Return) -> str:
    return "never" if result.payback_months is None else f"{result.payback_months:.1f} months"


def adrs(e: Evidence) -> list[str]:
    accepted = [i.name for i in e.ideas if i.accepted]
    refused = [i.name for i in e.ideas if not i.accepted]
    records = [
        (
            "Keep the old interface as a shim",
            "library maintainer",
            f"Version 2 has {sum(f.bump == 'major' for f in e.findings)} breaking changes, and many"
            " services call the router.",
            "We ship the version 1 interface on top of version 2, with a warning and a call count.",
            "One release that everybody adopts on the same day. Two full versions side by side for"
            " a year, with every fix made twice.",
            "The shim still has callers after two minor releases.",
        ),
        (
            "Decide the canary with a sequential interval and a separate safety limit",
            "platform engineer",
            f"People will look at the canary daily. The harmful version changed all misroutes by"
            f" {_change(e.harmful)} and still sent more safety tickets to the wrong queue.",
            "We use an interval that stays valid for repeated looks, and we judge safety tickets on"
            " their own.",
            "A fixed test with one look at the end, which reacts late to harm. A single average,"
            " which hides the safety problem.",
            "Tickets start to depend on each other, for example many from one customer.",
        ),
        (
            "Accept policy updates only with a held-out gain",
            "support operations lead",
            "Feedback suggests new policies every week, and some only repeat the past.",
            f"An update needs a lower limit above zero on later tickets and no additional safety"
            f" errors. Accepted now: {', '.join(accepted) or 'none'}."
            f" Refused: {', '.join(refused) or 'none'}.",
            "Trusting the gain on the tickets that produced the idea. Letting the router learn live"
            " without a gate.",
            "Fewer than 1,000 labelled tickets arrive in a month.",
        ),
    ]
    template = (
        "# ADR {n}: {title}\n\nStatus: proposed. Owner: {owner}.\n\n## Context\n\n{context}\n\n"
        "## Decision\n\n{decision}\n\n## Rejected\n\n{rejected}\n\n## Reopen when\n\n{reopen}\n"
    )
    keys = ("title", "owner", "context", "decision", "rejected", "reopen")
    return [
        template.format(n=n, **dict(zip(keys, record, strict=True)))
        for n, record in enumerate(records, 1)
    ]
