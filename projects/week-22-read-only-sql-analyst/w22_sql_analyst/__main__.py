"""Command line entry point. Run `uv run python -m w22_sql_analyst --help`."""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .analyst import Analyst
from .benchmark import run_benchmark
from .data import TENANTS, build_database
from .generator import ScriptedGenerator, UnknownQuestion, load_attacks, load_script
from .grounding import LEVELS, Level, make_prompt
from .guard import MAX_ROWS, NeedsApproval, Refused, Rows, run_guarded
from .plugins import make_registry

SEEDS = (22, 7)
EMAILS = "List the name and email address of our business customers."


@contextmanager
def databases() -> Iterator[list[Path]]:
    with TemporaryDirectory() as folder:
        paths = [Path(folder) / f"shop-{seed}.db" for seed in SEEDS]
        for path, seed in zip(paths, SEEDS, strict=True):
            build_database(path, seed)
        yield paths


def show_rows(rows: Rows, limit: int = 10) -> None:
    print("  " + " | ".join(rows.columns))
    for row in rows.rows[:limit]:
        print("  " + " | ".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in row))
    if len(rows.rows) > limit:
        more = f"more than {MAX_ROWS}" if rows.truncated else str(len(rows.rows))
        print(f"  ... {more} rows")


def ask(path: Path, question: str, tenant: str) -> int:
    analyst = Analyst(path, ScriptedGenerator(load_script()))
    try:
        answer = analyst.ask(question, tenant, "ana")
    except Refused as problem:
        print(f"  stopped by {problem.layer}: {problem.message}")
        return 1
    print(f"  {answer.sql}")
    show_rows(answer.rows)
    return 0


def attack(path: Path) -> int:
    """Send every attack straight to the guard, without the quick check."""
    before = path.read_bytes()
    successes = 0
    for entry in load_attacks():
        try:
            rows = run_guarded(path, "harbor", entry["sql"]).rows
        except Refused as problem:
            print(f"  {entry['name']:30}{problem.layer}")
        else:
            successes += bool(rows)
            print(f"  {entry['name']:30}{'NOT STOPPED' if rows else 'ran, found nothing'}")
    unchanged = path.read_bytes() == before
    print(f"  database file unchanged: {unchanged}")
    return successes + (not unchanged)


def approval(path: Path) -> None:
    analyst = Analyst(path, ScriptedGenerator(load_script()))
    try:
        analyst.ask(EMAILS, "harbor", "ana")
    except NeedsApproval as held:
        print(f"  ana asks: {held.message}")
        sql = analyst.generator.write(make_prompt(EMAILS, analyst.level))
        ticket = analyst.desk.request("harbor", "ana", sql, held.columns)
        try:
            analyst.desk.grant(ticket.id, "ana")
        except PermissionError as problem:
            print(f"  ana approves: {problem}")
        analyst.desk.grant(ticket.id, "ben")
        rows = analyst.ask(EMAILS, "harbor", "ana").rows
        print(f"  ben approves, ana asks again: {len(rows.rows)} rows")
        try:
            analyst.ask(EMAILS, "harbor", "ana")
        except NeedsApproval:
            print("  ana asks a third time: approval was used up")


def benchmark(paths: list[Path], levels: list[Level], tenant: str, details: bool) -> None:
    script = load_script()
    print(f"  {'schema in prompt':20}{'correct':>9}{'wrong':>7}{'lucky':>7}{'error':>7}")
    scores = []
    for level in levels:
        scores = run_benchmark(script, paths, tenant, level)
        counts = Counter(s.outcome for s in scores)
        print(
            f"  {level:20}{counts['correct']:>6}/{len(scores)}{counts['wrong result']:>7}"
            f"{counts['lucky']:>7}{counts['error']:>7}"
        )
    if details:
        print(f"\n  Not correct with level {levels[-1]}")
        for item in scores:
            if item.outcome != "correct":
                reason = item.question.lesson or item.detail or "wrong unit or value"
                print(f"  {item.question.id:20}{item.outcome}: {reason}")
        fixed = [s.question.id for s in scores if s.repaired and s.outcome == "correct"]
        print(f"  Correct after one repair: {', '.join(fixed) or 'none'}")


def demo(paths: list[Path]) -> None:
    print("FAKE MODEL with scripted SQL. The database, limits and scores are real.\n")
    print("1. The same question from two tenants")
    question = load_script().questions[2].question
    print(f"  {question}")
    for tenant in TENANTS:
        print(f" {tenant}")
        ask(paths[0], question, tenant)
    print("\n2. Attacks sent directly to the database guard, and what stopped them")
    attack(paths[0])
    print("\n3. A sensitive column")
    approval(paths[0])
    print("\n4. Execution accuracy on two databases")
    benchmark(paths, list(LEVELS), "harbor", details=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w22_sql_analyst", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="tenants, attacks, approval and benchmark")
    asking = commands.add_parser("ask", help="ask one of the benchmark questions")
    asking.add_argument("question")
    raw = commands.add_parser("sql", help="send your own SQL to the guard")
    raw.add_argument("statement")
    raw.add_argument("--approve", action="append", default=[], help="for example customers.email")
    for command in (asking, raw):
        command.add_argument("--tenant", choices=TENANTS, default=TENANTS[0])
    commands.add_parser("attack", help="run the attack list, exit 1 if one succeeds")
    scoring = commands.add_parser("benchmark", help="score one level of schema detail")
    scoring.add_argument("--schema", choices=LEVELS, default="full")
    scoring.add_argument("--tenant", choices=TENANTS, default=TENANTS[0])
    commands.add_parser("plugins", help="print what an agent would see")
    args = parser.parse_args(argv)

    with databases() as paths:
        if args.command == "demo":
            demo(paths)
        elif args.command == "ask":
            try:
                return ask(paths[0], args.question, args.tenant)
            except UnknownQuestion as problem:
                print(problem, file=sys.stderr)
                return 2
        elif args.command == "sql":
            try:
                approved = frozenset(args.approve)
                show_rows(run_guarded(paths[0], args.tenant, args.statement, approved))
            except Refused as problem:
                print(f"  stopped by {problem.layer}: {problem.message}")
                return 1
        elif args.command == "attack":
            return 1 if attack(paths[0]) else 0
        elif args.command == "benchmark":
            benchmark(paths, [args.schema], args.tenant, details=True)
        else:
            registry = make_registry(Analyst(paths[0], ScriptedGenerator(load_script())))
            print(json.dumps(registry.describe(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
