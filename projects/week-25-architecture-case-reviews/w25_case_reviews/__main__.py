"""Command line entry point. Run `uv run python -m w25_case_reviews --help`."""

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .contracts import FIXTURES, Answer, Case, load_answer, load_cases
from .estimate import check, estimate, tipping_point, viable
from .governance import APPROVERS, Approval, approval_problems, tier
from .migrate import plan_waves
from .review import BUZZWORDS, PASS_MARK, buzzword_score, review, share
from .tco import break_even, compare, load_offers


def show_review(case: Case, answer: Answer) -> bool:
    findings = review(case, answer)
    for f in findings:
        print(f"  {f.score}/2 {f.check:15} {f.feedback}  [{f.evidence}]")
    passed = share(findings) >= PASS_MARK
    words = f"buzzword counter: {buzzword_score(answer)}/{len(BUZZWORDS)}"
    print(f"  Total {share(findings):.0%}, {'pass' if passed else 'revise'}  ({words})")
    return passed


def show_tco(cases: float, months: int) -> None:
    offers = load_offers()
    c = compare(offers["buy"], offers["build"], cases, months)
    print(f"Build or buy: {cases:,.0f} cases a month for {months} months, invented cost ranges")
    print(f"  buy    p10 {c.buy_p10:>9,.0f}   p50 {c.buy_p50:>9,.0f}   p90 {c.buy_p90:>9,.0f}")
    print(
        f"  build  p10 {c.build_p10:>9,.0f}   p50 {c.build_p50:>9,.0f}   p90 {c.build_p90:>9,.0f}"
    )
    volume = break_even(offers["buy"], offers["build"], months)
    where = "never" if volume is None else f"above {volume:,.0f} cases a month"
    print(f"  Build is cheaper in {c.build_wins:.0%} of 4,000 draws; on likely values, {where}")


def show_case(case: Case) -> None:
    print(f"{case.title}\n{case.situation}\n")
    print("Load: " + ", ".join(f"{k} {v:g}" for k, v in case.load.model_dump().items()))
    for r in case.requirements:
        print(f"  {r.id}  {r.text}  ({r.metric} {r.op} {r.limit:g})")
    for option in case.options:
        print(f"\n{option.name}: {', '.join(c.name for c in option.components)}")
        for r in check(case, option):
            print(f"  {'ok' if r.passed else 'NO':3}{r.requirement} {r.metric} {r.actual:,.4g}")
    print(f"\nGovernance facts: {', '.join(case.governance_facts)}")
    for s in case.systems:
        extra = f", needs {', '.join(s.needs)}" if s.needs else ""
        way = "reversible" if s.reversible else "one way"
        print(f"  move {s.id}: {s.users} users, risk {s.risk}, {way}{extra}")


def template(case: Case) -> str:
    answer = json.loads((FIXTURES / "answer-weak.json").read_text())
    blank = {"summary": "", "claims": [], "rejected": [], "failures": [], "waves": []}
    answer |= blank | {"case": case.id, "chosen": case.options[0].name}
    answer["estimates"] = dict.fromkeys(answer["estimates"], 0)
    answer["governance"] = {"tier": 1, "approver": "team"}
    answer["reopen_when"] = {"field": "daily_requests", "value": case.load.daily_requests}
    return json.dumps(answer, indent=2)


def demo() -> None:
    cases = load_cases()
    print("Five cases, estimated with example prices and invented loads")
    print(f"  {'case':18}{'peak rps':>9}{'tokens/s':>10}{'index GB':>10}{'cost/month':>12}  passes")
    for case in cases.values():
        passing = viable(case)
        n = estimate(case.load, passing[0])
        print(
            f"  {case.id:18}{n.peak_qps:9.2f}{n.peak_tokens_per_second:10,.0f}{n.index_gb:10.1f}"
            f"{n.monthly_cost:12,.0f}  {', '.join(o.name for o in passing)}"
        )
    support = cases["support-assistant"]
    limit = tipping_point(support, viable(support)[0], "daily_requests")
    print(f"  support-assistant holds until about {limit or 0:,.0f} requests a day\n")
    show_tco(30_000, 36)
    print("\nMigration waves for support-assistant")
    for number, wave in enumerate(plan_waves(support.systems, support.wave_capacity), 1):
        print(f"  {number}. {', '.join(wave)}")
    print("\nAn approval that stops being valid")
    controls = frozenset({"register entry", "evaluation", "named owner", "way back"})
    then = frozenset({"public_output", "personal_data"})
    approval = Approval(then, APPROVERS[tier(then)], controls, decided_day=0)
    print(f"  day 60, same facts: {approval_problems(approval, set(then), 60) or 'valid'}")
    for problem in approval_problems(approval, set(then) | {"acts_alone", "hard_to_undo"}, 60):
        print(f"  day 60, now sends refunds: {problem}")
    for name in ("good", "weak"):
        print(f"\nReview of answer-{name}.json")
        show_review(support, load_answer(FIXTURES / f"answer-{name}.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w25_case_reviews", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="estimates, cost, waves, governance and two reviews")
    cases = load_cases()
    for name in ("case", "template"):
        commands.add_parser(name).add_argument("id", choices=sorted(cases))
    commands.add_parser("review", help="score an answer file").add_argument("answer", type=Path)
    tco = commands.add_parser("tco", help="compare build and buy at your own volume")
    tco.add_argument("--cases", type=float, default=30_000)
    tco.add_argument("--months", type=int, default=36)
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
    elif args.command == "case":
        show_case(cases[args.id])
    elif args.command == "template":
        print(template(cases[args.id]))
    elif args.command == "tco":
        show_tco(args.cases, args.months)
    else:
        try:
            answer = load_answer(args.answer)
            if answer.case not in cases:
                raise ValueError(f"unknown case {answer.case!r}")
            return 0 if show_review(cases[answer.case], answer) else 1
        except (OSError, ValidationError, ValueError) as exc:
            print(f"Cannot review this answer: {exc}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
