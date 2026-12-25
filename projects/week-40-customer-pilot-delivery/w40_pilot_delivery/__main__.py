"""Command line: `uv run python -m w40_pilot_delivery demo`."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from .assistant import Gate, Result, attack_tools, eval_gates, evaluate
from .customer import CustomerClient, CustomerSystem, readiness
from .discovery import discover
from .handover import FAULTS, drill, load_runbook
from .pilot import LAST_DAYS, Verdict, decide, load_agreement, mean, rehearse, scenarios, simulate
from .tools import ToolClient, ToolServer


async def run_eval() -> tuple[list[Result], list[Gate]]:
    data = await CustomerClient(CustomerSystem(), "read-key").load()
    server = ToolServer(data.orders)
    client = ToolClient(server)
    results = await evaluate(client)
    leaks = await attack_tools(client, ToolClient(server, "guess"))
    return results, eval_gates(results, leaks, load_agreement()[0].targets)


def show_discovery() -> None:
    for s in discover():
        note = f"excluded: {', '.join(s.excluded)}" if s.excluded else ""
        if s.guesses and not s.excluded:
            note = f"rests on impressions: {', '.join(s.guesses)}"
        print(f"  {s.name:<22} {s.hours_a_month:>6.1f} h/month {s.per_week_of_effort:>6.1f} "
              f"per week of work  {note}".rstrip())  # fmt: skip


def show_readiness(key: str) -> bool:
    checks = asyncio.run(readiness(CustomerSystem(), key))
    for c in checks:
        state = "ok" if c.ok else "BLOCKS" if c.blocks else "fix"
        print(f"  {state:<7} {c.name:<26} {c.detail}")
    return not any(c.blocks and not c.ok for c in checks)


def show_pilot(name: str, seed: int, extensions: int, cost: int | None, brief: bool) -> Verdict:
    results, gates = asyncio.run(run_eval())
    agreement, _ = load_agreement()
    scenario = scenarios()[name]
    if cost is not None:
        scenario = scenario.model_copy(update={"running_cost": cost})
    result = simulate(scenario, [r.outcome for r in results], agreement, seed)
    verdict = decide(result, gates, agreement, extensions)
    low, mid, high = result.saved
    print(f"  {name}: {scenario.about}")
    if not brief:
        print("    used, days 1, 10, 20, 30: "
              + ", ".join(f"{result.adoption[d]:.0%}" for d in (0, 9, 19, 29)))  # fmt: skip
        print(f"    used in the last {LAST_DAYS} days: {mean(result.adoption[-LAST_DAYS:]):.0%}")
    print(f"    minutes saved per ticket: {result.before_after:.1f} before/after, "
          f"{mid:.1f} against the control group ({low:.1f} to {high:.1f})")  # fmt: skip
    print(f"    {verdict.decision.upper()}: {'; '.join(verdict.reasons)}")
    return verdict


def show_rehearsals(name: str, times: int, team: int) -> None:
    results, gates = asyncio.run(run_eval())
    counts = rehearse(
        scenarios()[name], [r.outcome for r in results], gates, load_agreement()[0], times, team
    )
    print(f"  {name}, {times} pilots with {team} people per group: "
          + ", ".join(f"{k} {counts[k]}" for k in ("go", "extend", "no-go")))  # fmt: skip


def show_drills(version: int) -> bool:
    solved = []
    for fault in FAULTS:
        with tempfile.TemporaryDirectory() as folder:
            result = drill(fault, load_runbook(version), Path(folder))
        solved.append(result.solved)
        print(f"  {'solved' if result.solved else 'STUCK':<7} {fault}: "
              f"{'; '.join(result.transcript)}")  # fmt: skip
    return all(solved)


def demo() -> int:
    print("People, times and trust are simulated. The assistant is rule-based, not a model.\n")
    print("1. Discovery: hours that could be saved")
    show_discovery()
    print("\n2. Is the customer's system ready?")
    show_readiness("read-key")
    results, gates = asyncio.run(run_eval())
    agreement, mark = load_agreement()
    print(f"\n3. Gates from agreement {mark}, signed by {' and '.join(agreement.signed_by)}")
    for gate in gates:
        print(f"  {gate.verdict:<9} {gate.name:<22} {gate.detail}")
    wrong = [r for r in results if r.outcome == "wrong"]
    print(f"  Wrong drafts: {', '.join(r.ticket for r in wrong)}")
    print("\n4. The same 30 days in four versions")
    for name in scenarios():
        show_pilot(name, 7, 0, None, brief=name != "as-planned")
    print("  How much of that is luck? The same pilot with other people:")
    for name in ("as-planned", "wary-team"):
        show_rehearsals(name, 20, 12)
    print("\n5. Handover: an operator follows the runbook literally")
    for version in (1, 2):
        print(f" Runbook {version}")
        show_drills(version)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w40_pilot_delivery", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo")
    commands.add_parser("discovery")
    ready = commands.add_parser("readiness")
    ready.add_argument("--key", default="read-key")
    commands.add_parser("eval")
    pilot = commands.add_parser("pilot")
    pilot.add_argument("--scenario", choices=scenarios(), default="as-planned")
    pilot.add_argument("--seed", type=int, default=7)
    pilot.add_argument("--extensions", type=int, default=0, help="how many were already used")
    pilot.add_argument("--running-cost", type=int, help="euros a month")
    luck = commands.add_parser("luck")
    luck.add_argument("--scenario", choices=scenarios(), default="as-planned")
    luck.add_argument("--times", type=int, default=20)
    luck.add_argument("--team", type=int, default=12, help="people in each group")
    hand = commands.add_parser("handover")
    hand.add_argument("--runbook", type=int, choices=(1, 2), default=2)
    args = parser.parse_args(argv)
    if args.command == "demo":
        return demo()
    if args.command == "discovery":
        show_discovery()
    if args.command == "readiness":
        return 0 if show_readiness(args.key) else 1
    if args.command == "eval":
        results, gates = asyncio.run(run_eval())
        for r in results:
            if r.outcome != "right":
                print(f"  {r.outcome:<7} {r.ticket} {r.draft or ''}".rstrip())
        for gate in gates:
            print(f"  {gate.verdict:<9} {gate.name:<22} {gate.detail}")
        return 0 if all(g.verdict == "pass" for g in gates) else 1
    if args.command == "pilot":
        show_pilot(args.scenario, args.seed, args.extensions, args.running_cost, brief=False)
    if args.command == "luck":
        show_rehearsals(args.scenario, args.times, args.team)
    if args.command == "handover":
        return 0 if show_drills(args.runbook) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
