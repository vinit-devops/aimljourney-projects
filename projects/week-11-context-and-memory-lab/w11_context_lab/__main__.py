"""Command line entry point. Run `uv run python -m w11_context_lab --help`."""

import argparse
import sys
from collections import Counter

from .budget import BudgetExceeded
from .contracts import load_restricted, load_tasks, load_turns
from .evaluate import Result, explain, run_all
from .memory import MemoryStore
from .strategies import STRATEGIES, Settings, Strategy, build


def summary_row(name: str, results: list[Result]) -> str:
    passed = sum(r.passed for r in results)
    tokens = sum(r.prompt_tokens for r in results) / len(results)
    leaks = sum(bool(r.leaked) for r in results)
    foreign = sum(bool(r.foreign) for r in results)
    return f"{name:22}{passed:>4}/{len(results)}{tokens:>14.0f}{leaks:>15}{foreign:>15}"


HEADER = f"{'':22}{'success':>7}{'tokens/task':>14}{'tasks leaking':>15}{'cross-tenant':>15}"


def demo(settings: Settings) -> None:
    turns = load_turns()
    results = run_all(load_tasks(), turns, load_restricted(), settings)
    print(f"{len(turns)} turns, 2 tenants, {len(load_tasks())} tasks. Scripted reader, no model.\n")
    print(HEADER)
    for name in STRATEGIES:
        print(summary_row(name, results[name]))
    print(f"\n{'Task':6}{'What makes it hard':40}{'full':>10}{'compacted':>11}{'memory':>9}")
    for row in zip(*(results[s] for s in STRATEGIES), strict=True):
        cells = ["ok" if r.passed else "FAIL" for r in row]
        print(f"{row[0].task.id:6}{row[0].task.kind:40}{cells[0]:>10}{cells[1]:>11}{cells[2]:>9}")
    print("\nWhy each strategy failed")
    for name in STRATEGIES:
        reasons = Counter(explain(r) for r in results[name] if not r.passed)
        for reason, count in sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0])):
            print(f"  {name:11}{count:>3}  {reason}")


def show(task_id: str, strategy: Strategy, settings: Settings) -> int:
    turns, tasks = load_turns(), {t.id: t for t in load_tasks()}
    if task_id not in tasks:
        print(f"unknown task {task_id}", file=sys.stderr)
        return 2
    with MemoryStore() as store:
        store.observe_all(turns)
        window = build(strategy, tasks[task_id], turns, store, settings)
    print(window.render())
    for section in window.sections:
        print(f"-- {section.name}: {section.used} tokens, {len(section.dropped)} dropped")
    print(f"-- {window.remaining} tokens unused, {window.reply_reserve} reserved for the reply")
    return 0


def writes() -> None:
    with MemoryStore() as store:
        log = store.observe_all(load_turns())
        for entry in log:
            if entry.action != "ignored":
                print(f"{entry.turn}  {entry.action:10}{entry.reason}")
        ignored = sum(e.action == "ignored" for e in log)
        print(f"{ignored} turns ignored. Purge on day 30 removes {store.purge(30)} expired row(s).")


def sweep(name: str, values: list[int], settings: Settings) -> None:
    turns, tasks, restricted = load_turns(), load_tasks(), load_restricted()
    print(HEADER)
    for value in values:
        changed = Settings.model_validate({**settings.model_dump(), name: value})
        results = run_all(tasks, turns, restricted, changed)
        for strategy in STRATEGIES:
            print(summary_row(f"{name}={value} {strategy}", results[strategy]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w11_context_lab", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("demo", help="score the three strategies on every task")
    run.add_argument("--no-tenant-filter", action="store_true", help="break isolation on purpose")
    one = commands.add_parser("show", help="print the exact context for one task")
    one.add_argument("task")
    one.add_argument("strategy", choices=STRATEGIES)
    commands.add_parser("writes", help="print every memory write decision")
    many = commands.add_parser("sweep", help="vary one setting and compare")
    many.add_argument(
        "setting", choices=["window", "keep_last", "summary_words", "short_term", "top_k"]
    )
    many.add_argument("values", type=lambda v: [int(x) for x in v.split(",")])
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            demo(Settings(tenant_filter=not args.no_tenant_filter))
        elif args.command == "show":
            return show(args.task, args.strategy, Settings())
        elif args.command == "writes":
            writes()
        else:
            sweep(args.setting, args.values, Settings())
    except (BudgetExceeded, ValueError) as exc:
        print(f"Cannot build the context: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
