"""Command line: `uv run python -m w40_architecture_board demo`."""

import argparse
import sys

from .board import Decision, adr, decide
from .contracts import Hearing, load_hearing
from .disaster import rto_spread, run_drill, worst_drill
from .economics import cost_range, euros, monthly_cents
from .probes import LOGIN_ATTACKS, probe_login, probe_tools

MARK = {"met": "met", "missed": "MISSED", "unsupported": "rejected"}


def table(hearing: Hearing, decision: Decision) -> None:
    print(f"{'':<14}" + "".join(f"{o.option:<14}" for o in decision.options).rstrip())
    for index, control in enumerate(hearing.controls):
        cells = [MARK[o.findings[index].status] for o in decision.options]
        print(f"{control.id:<14}" + "".join(f"{c:<14}" for c in cells).rstrip())
    print(f"{'base month':<14}" + "".join(
        f"{euros(o.base_cost_cents):<14}" for o in decision.options))  # fmt: skip
    print(f"Outcome: {decision.outcome}. {decision.chosen or 'Nothing chosen'}: {decision.reason}.")


def demo() -> int:
    print("Sign-in and tool checks run over HTTP in this process. Outages run on a simulated")
    print("clock. Prices and documents are invented.\n")
    print("FIRST HEARING: the teams bring what they have")
    first = load_hearing(1)
    decision = decide(first)
    table(first, decision)
    print("\nWhy claims were rejected")
    for result in decision.options:
        for f in [f for f in result.findings if f.status == "unsupported"][:3]:
            print(f"  {result.option:<13} {f.control:<13} {f.detail}")
    print(f"\n{len(decision.questions)} questions from the board, for example")
    picked = [q for q in decision.questions if "We got" in q][:2]
    for question in picked + decision.questions[-2:]:
        print(f"  {question}")
    print("\nSECOND HEARING: measured evidence, a raised quota, one owner each")
    second = load_hearing(2)
    decision = decide(second)
    table(second, decision)
    for result in decision.options:
        for f in [f for f in result.findings if f.status == "missed"]:
            print(f"  {result.option:<13} {f.control:<13} {f.detail}")
    chosen = next(o for o in decision.options if o.option == decision.chosen)
    for c in chosen.conditions:
        print(f"  Condition: {c.what}\n    {c.who}, by {c.by}")
    print("\nOutage of the model provider, option two-routes, before and after")
    for number, hearing in ((1, first), (2, second)):
        drill, minute = worst_drill(hearing.option("two-routes").design, "provider")
        print(f"  hearing {number}, worst start (minute {minute}): {'; '.join(drill.timeline)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w40_architecture_board", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo")
    for name in ("hearing", "adr", "drill", "cost"):
        sub = commands.add_parser(name)
        sub.add_argument("--number", type=int, choices=(1, 2), default=2)
        if name == "drill":
            sub.add_argument("--option", default="two-routes")
            sub.add_argument("--failure", choices=("region", "provider"), default="region")
            sub.add_argument("--start", type=int, help="minute of the day, else the worst one")
            sub.add_argument("--probe-every", type=int)
            sub.add_argument("--failures-to-switch", type=int)
            sub.add_argument("--backup-every", type=int)
            sub.add_argument("--second-route", type=float, help="share of traffic, 0 to 1")
        if name == "cost":
            sub.add_argument("--requests", type=int, help="your own monthly volume")
    identity = commands.add_parser("identity")
    checks = ("state", "nonce", "audience", "expiry")
    identity.add_argument("--skip", action="append", choices=checks, default=[])
    args = parser.parse_args(argv)

    if args.command == "demo":
        return demo()
    if args.command == "identity":
        got_in = probe_login(args.skip)
        for name in LOGIN_ATTACKS:
            print(f"  {'GOT IN' if name in got_in else 'stopped':<8} {name}")
        print(f"  tool rules broken: {', '.join(probe_tools()) or 'none'}")
        return 1 if got_in else 0
    hearing = load_hearing(args.number)
    if args.command == "adr":
        print(adr(hearing, decide(hearing)))
    if args.command == "hearing":
        decision = decide(hearing)
        table(hearing, decision)
        print("\n".join(f"  {q}" for q in decision.questions))
        return 0 if decision.chosen else 1
    if args.command == "cost":
        for option in hearing.options:
            row = cost_range(hearing, option)
            if args.requests:
                row = {"yours": monthly_cents(hearing, option, args.requests)}
            print(f"  {option.name:<13} " + ", ".join(f"{k} {euros(v)}" for k, v in row.items()))
    if args.command == "drill":
        design = hearing.option(args.option).design
        changes = {
            "probe_every_minutes": args.probe_every,
            "failures_to_switch": args.failures_to_switch,
            "backup_every_minutes": args.backup_every,
            "second_route_share": args.second_route,
        }
        data = design.model_dump() | {k: v for k, v in changes.items() if v is not None}
        design = type(design).model_validate(data)
        drill, minute = worst_drill(design, args.failure)
        if args.start is not None:
            drill, minute = run_drill(design, args.failure, 1440 + args.start), args.start
        print(f"{args.option}, {args.failure} fails at minute {minute} of the day")
        print("\n".join(f"  {line}" for line in drill.timeline))
        spread = rto_spread(design, args.failure)
        print(f"RTO {drill.rto}, RPO {drill.rpo} minutes. Over all 1,440 starts the RTO runs from "
              f"{min(spread)} to {max(spread)}.")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
