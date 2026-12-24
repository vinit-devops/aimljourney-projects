"""Command line entry point. Run `uv run python -m w09_workflow_agent --help`."""

import argparse
import sys

from .adapters import Budget, MemoryShop
from .domain import Verdict, load_orders, load_tickets
from .evaluate import DESKS, USD_PER_MILLION_TOKENS, Scored, blend, build, evaluate, report
from .scripted_model import ScriptedModel


def run_all(budget: Budget | None = None) -> dict[str, list[Scored]]:
    tickets, orders, model = load_tickets(), load_orders(), ScriptedModel()
    return {name: evaluate(name, tickets, orders, model, budget) for name in DESKS}


def say(verdicts: list[Verdict]) -> str:
    return ", ".join(
        f"{v.action} {v.order_id}" + (f" ${v.cents / 100:.2f}" if v.cents else "") for v in verdicts
    )


def show_table(runs: dict[str, list[Scored]]) -> None:
    reports = {name: report(rows) for name, rows in runs.items()}
    print(f"{'':30}" + "".join(f"{n:>14}" for n in runs))
    for kind in ("simple", "complex"):
        cells = [report([r for r in rows if r.ticket.kind == kind]) for rows in runs.values()]
        print(
            f"{'solved, ' + kind + ' tickets':30}" + "".join(f"{c.success:>14.0%}" for c in cells)
        )
    lines = {
        "solved, all": lambda r: f"{r.success:.0%}",
        "handed to a person": lambda r: f"{r.handed_over:.0%}",
        "wrong": lambda r: f"{r.wrong:.0%}",
        "paid out by mistake": lambda r: f"${r.overpaid_usd:.2f}",
        "record and rule in the log": lambda r: f"{r.traceable:.0%}",
        "model calls, mean (most)": lambda r: f"{r.calls:.1f} ({r.most_calls})",
        "tokens per ticket": lambda r: f"{r.tokens:.0f}",
        "simulated seconds": lambda r: f"{r.seconds:.1f}",
        "example $ per 1,000 tickets": lambda r: f"{r.usd_per_thousand:.2f}",
    }
    for label, cell in lines.items():
        print(f"{label:30}" + "".join(f"{cell(r):>14}" for r in reports.values()))


def show_failures(runs: dict[str, list[Scored]]) -> None:
    for name, rows in runs.items():
        print(f"  {name}")
        for r in rows:
            if not r.success:
                why = f" [{r.result.stopped} budget]" if r.result.stopped else ""
                print(f"    {r.ticket.id}  {say(r.result.verdicts)}{why}", end="")
                print(f"  (should be {say(r.ticket.expected)})")


def show_trace(ticket_id: str, desk: str) -> int:
    ticket = next((t for t in load_tickets() if t.id == ticket_id), None)
    if ticket is None:
        print(f"no ticket called {ticket_id}", file=sys.stderr)
        return 2
    result = build(desk, MemoryShop(load_orders()), ScriptedModel()).handle(ticket)
    print(f"{ticket.id} through the {desk}: {ticket.text}")
    for number, event in enumerate(result.events, 1):
        print(f"  {number:2} {event.kind:9}{event.order_id or '':9}{event.detail}")
    print(f"  result: {say(result.verdicts)}")
    print(f"  wanted: {say(ticket.expected)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w09_workflow_agent", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="score all four designs and list their failures")
    trace = commands.add_parser("trace", help="show every step for one ticket")
    trace.add_argument("ticket")
    trace.add_argument("--desk", choices=DESKS, default="agent")
    mix = commands.add_parser("mix", help="re-weight the results for your traffic")
    mix.add_argument("--simple-share", type=float, default=0.9)
    limits = commands.add_parser("budget", help="run the agents under other limits")
    limits.add_argument("--turns", type=int, default=5)
    limits.add_argument("--tokens", type=int, default=12_000)
    limits.add_argument("--seconds", type=float, default=30.0)
    args = parser.parse_args(argv)
    if args.command == "demo":
        runs = run_all()
        print(f"{len(load_tickets())} refund tickets, one rule-based stand-in for the model\n")
        show_table(runs)
        print("\nWhat went wrong")
        show_failures(runs)
    elif args.command == "trace":
        return show_trace(args.ticket, args.desk)
    elif args.command == "mix":
        if not 0 <= args.simple_share <= 1:
            print("--simple-share must be between 0 and 1", file=sys.stderr)
            return 2
        print(f"Traffic with {args.simple_share:.0%} simple tickets, at an example price of")
        print(f"${USD_PER_MILLION_TOKENS:.2f} per million tokens\n")
        print(f"{'':14}{'solved':>8}{'wrong':>8}{'$ per 1,000':>13}{'$ per 1,000 solved':>20}")
        for name, rows in run_all().items():
            r = blend(rows, args.simple_share)
            each = r.usd_per_thousand / r.success
            print(f"{name:14}{r.success:8.0%}{r.wrong:8.0%}{r.usd_per_thousand:13.2f}{each:20.2f}")
    else:
        budget = Budget(args.turns, args.tokens, args.seconds)
        runs = run_all(budget)
        show_table(runs)
        for name, rows in runs.items():
            stopped = [r.ticket.id for r in rows if r.result.stopped]
            print(f"stopped by budget, {name}: {' '.join(stopped) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
