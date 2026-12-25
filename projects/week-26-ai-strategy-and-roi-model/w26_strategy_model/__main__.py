"""Command line entry point. Run `uv run python -m w26_strategy_model --help`."""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from .contracts import Measurement, Portfolio, load_evidence, load_portfolio
from .documents import rfc, roadmap, runbook_gaps, runbooks, timeline
from .plan import Decision, Plan, decide, judge, make_plan, replan

NOW = 9  # the month in which the evidence in the fixture is reviewed


def show_forecasts(portfolio: Portfolio) -> None:
    print(f"{'':16}{'p10':>7}{'p50':>7}{'p90':>7}{'chance':>8}  risk committee")
    for name, (f, verdict) in judge(portfolio).items():
        print(
            f"{name:16}{f.p10:7,.0f}{f.p50:7,.0f}{f.p90:7,.0f}{f.chance:8.0%}  {verdict.decision}"
        )
        if verdict.decision != "approved":
            print(f"{'':47}{verdict.reason}")


def show_plan(portfolio: Portfolio, plan: Plan) -> None:
    print("\n".join(timeline(portfolio, plan)))
    for name, reason in plan.left_out.items():
        print(f"  left out: {name}, {reason}")


def show_decisions(decisions: list[Decision]) -> None:
    print(f"{'worth of carrying on':22}{'before p50':>11}{'after p50':>11}{'chance':>15}  decision")
    for d in decisions:
        chance = f"{d.before.chance:.0%} to {d.after.chance:.0%}"
        print(f"{d.initiative:22}{d.before.p50:11,.0f}{d.after.p50:11,.0f}{chance:>15}  {d.action}")


def demo(portfolio: Portfolio, evidence: list[Measurement]) -> None:
    print(f"{portfolio.company}: simulated from invented ranges, thousands, over 24 months\n")
    show_forecasts(portfolio)
    print("\nPlan at the start (# build, = live, x stopped)")
    plan = make_plan(portfolio)
    show_plan(portfolio, plan)
    print(f"\nEvidence reviewed at the start of month {NOW}")
    for m in evidence:
        worth = "" if m.value_at_full is None else f", value at full use {m.value_at_full:g}"
        print(f"  {m.initiative}: {m.adoption:.0%} using it after {m.months_live} months{worth}")
    decisions = decide(portfolio, plan, evidence, NOW)
    show_decisions(decisions)
    print("\nPlan after the evidence")
    changed = replan(portfolio, plan, decisions, NOW)
    show_plan(portfolio, changed)
    for gap in runbook_gaps(portfolio, changed):
        print(f"  gap: {gap}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w26_strategy_model", description=__doc__)
    parser.add_argument("command", choices=["demo", "what-if", "rfc", "roadmap", "runbooks"])
    parser.add_argument("--portfolio", type=Path, help="your own portfolio.json")
    parser.add_argument("--evidence", type=Path, help="your own evidence.json")
    parser.add_argument("--capacity", type=int, help="people available each month")
    parser.add_argument("--initiative", default="voice-notes", help="what-if: which one")
    parser.add_argument("--adoption", type=float, default=0.3, help="what-if: measured share")
    parser.add_argument("--months-live", type=int, default=4, help="what-if: when it was measured")
    args = parser.parse_args(argv)
    try:
        portfolio = load_portfolio(args.portfolio) if args.portfolio else load_portfolio()
        if args.capacity is not None:
            portfolio = portfolio.model_copy(update={"capacity": args.capacity})
        evidence = load_evidence(args.evidence) if args.evidence else load_evidence()
        if args.command == "demo":
            demo(portfolio, evidence)
            return 0
        plan = make_plan(portfolio)
        if args.command == "what-if":
            fact = Measurement(
                initiative=args.initiative,
                months_live=args.months_live,
                adoption=args.adoption,
                source="what-if",
            )
            show_decisions(decide(portfolio, plan, [fact], NOW))
            return 0
        decisions = decide(portfolio, plan, evidence, NOW)
        changed = replan(portfolio, plan, decisions, NOW)
    except (OSError, ValidationError, ValueError) as exc:
        print(f"Cannot plan this: {exc}", file=sys.stderr)
        return 2
    if args.command == "rfc":
        print(rfc(portfolio, changed, decisions), end="")
    else:
        print({"roadmap": roadmap, "runbooks": runbooks}[args.command](portfolio, changed), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
