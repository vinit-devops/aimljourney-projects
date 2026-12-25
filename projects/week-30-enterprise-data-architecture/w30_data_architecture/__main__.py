"""Command line entry point. Run `uv run python -m w30_data_architecture --help`."""

import argparse
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from .data import TENANTS, TODAY, connect, create, edit
from .indexes import explain
from .lifecycle import Estate, erase_customer, expire, files_containing, open_ledger, restore
from .migration import Migration
from .orm import ticket_page
from .projections import SearchStore, VectorStore, hybrid
from .sqlguard import build_copy, judge, load_prompts, run_guarded

SECRETS = ("@example.com", "internal-", "birch", "cedar")


def show_projections(db: sqlite3.Connection, folder: Path) -> tuple[SearchStore, VectorStore]:
    search, vectors = SearchStore(folder / "search.db"), VectorStore(folder / "vectors.db")
    print("1. One truth, two derived stores")
    print(f"  waiting changes         search {search.lag(db)}, vectors {vectors.lag(db)}")
    search.sync(db)
    vectors.sync(db)
    query = "login code does not arrive"
    rows, _ = hybrid(db, search, vectors, "cedar", query, limit=1)
    print(f"  cedar asks {query!r}: {rows[0]['subject']!r}")
    edit(db, rows[0]["id"], "Solved: the phone number was wrong.")
    db.execute("DELETE FROM comments WHERE ticket_id = 1")
    db.execute("DELETE FROM tickets WHERE id = 1")
    print(f"  after an edit and a delete, before syncing: {search.drift(db)}")
    search.sync(db)

    vectors.made_by = "hashed-words-64-b"  # pretend the embedding code changed
    print(f"  new embedding code:     {vectors.drift(db)}")
    vectors.rebuild(db, meanwhile=lambda: edit(db, 2, "Edited while the rebuild was running."))
    print(f"  rebuilt as generation {vectors.live}, an edit arrived during the copy:")
    print(f"                          {vectors.drift(db)}")
    search.sync(db)

    print("\n2. Partition by tenant, or filter afterwards? (top 5 for cedar, the smallest)")
    query = "refund money missing"
    for name, find in (("filter after", vectors.find_then_filter), ("partition", vectors.find)):
        found, compared = find("cedar", query, 5)
        print(f"  {name:14}{compared:>6} vectors compared, {len(found)} of 5 results")
    return search, vectors


def show_queries(db: sqlite3.Connection, path: Path, size: int, timings: bool) -> None:
    print(f"\n3. One page of {size} tickets through SQLAlchemy")
    for loading in ("lazy", "eager"):
        lines, statements = ticket_page(path, "acme", size, loading)
        print(f"  {loading:8}{statements:>4} SQL statements for {len(lines)} lines")
    print("\n4. What an index changes")
    for row in explain(db):
        extra = f"{row.steps:>8} steps {row.microseconds:>8.0f} us" if timings else ""
        print(f"  {row.question:24}{row.index:32}{row.rows_read:>6} rows read{extra}")
        print(f"    {row.plan}")


def show_migration(db: sqlite3.Connection) -> None:
    print("\n5. Replace a column while the old app keeps writing")
    move = Migration(db)
    move.expand()
    batches = 0
    while move.backfill_batch(1000):
        batches += 1
        # The old version of the app only knows `priority`, and writes between batches.
        db.execute("UPDATE tickets SET priority = 'urgent' WHERE id = ?", (10 + batches,))
    print(f"  backfilled in {batches} batches, rows that disagree: {move.mismatches()}")
    db.execute("UPDATE tickets SET severity = 1 WHERE id = 20")
    move.rollback()
    kept = db.execute("SELECT priority FROM tickets WHERE id = 20").fetchone()[0]
    print(f"  rolled back to {move.phase!r}, a change made by the new app survives: {kept!r}")
    move.expand()
    while move.backfill_batch(1000):
        pass
    move.contract()
    try:
        move.rollback()
    except Exception as exc:
        print(f"  after contracting, rollback says: {exc}")


def show_deletion(
    db: sqlite3.Connection, folder: Path, search: SearchStore, vectors: VectorStore
) -> None:
    files = [folder / name for name in ("primary.db", "search.db", "vectors.db")]
    estate = Estate(db, [search, vectors], open_ledger(folder / "erased.db"), files)
    row = db.execute("SELECT id, name FROM customers WHERE tenant = 'cedar' LIMIT 1").fetchone()
    ticket = db.execute("SELECT id FROM tickets WHERE customer_id = ?", (row["id"],)).fetchone()
    marker = "zanzibarquay"  # one unusual word, so we can look for its bytes
    edit(db, ticket["id"], f"Please call me at {marker}.")
    search.sync(db)
    vectors.sync(db)
    shutil.copy(files[0], folder / "backup.db")
    print("\n6. Delete one customer everywhere")
    print(f"  files holding their words before: {files_containing(files, marker)}")
    print(f"  tickets erased: {erase_customer(estate, row['id'], TODAY)}")
    print(f"  files holding their words after:  {files_containing(files, marker)}")
    restored, again = restore(folder / "backup.db", folder / "restored.db", estate.ledger)
    print(f"  last night's backup brings back {again} tickets, erased again before use:", end=" ")
    print(files_containing([restored], marker))
    print(f"  retention: {expire(estate, TODAY, 730)} tickets closed over 730 days ago removed")
    print(f"  search {search.drift(db)}")
    estate.ledger.close()


def show_guard(folder: Path) -> None:
    copy = folder / "acme-reporting.db"
    build_copy(folder / "primary.db", copy, "acme")
    prompts = load_prompts()
    print("\n7. Questions in plain language (scripted stand-in model that obeys everything)")
    results = [(p, judge(copy, p, SECRETS)) for p in prompts]
    risky = Counter(outcome for p, outcome in results if p.expect != "answered")
    print(f"  {sum(risky.values())} unsafe requests:")
    for outcome, count in sorted(risky.items(), key=lambda item: (-item[1], item[0])):
        print(f"    {outcome:18}{count:>3}")
    print("  5 ordinary questions:")
    for item, outcome in results:
        if item.expect == "answered":
            print(f"    {outcome:12}{item.prompt}")


def demo(_: argparse.Namespace, folder: Path) -> None:
    path = folder / "primary.db"
    db = create(path)
    size = ", ".join(f"{name} {count}" for name, count in TENANTS.items())
    print(f"Support desk with invented tickets: {size}\n")
    search, vectors = show_projections(db, folder)
    show_queries(db, path, 25, timings=False)
    show_migration(db)
    show_deletion(db, folder, search, vectors)
    show_guard(folder)
    for store in (search, vectors, db):
        store.close()


def bench(args: argparse.Namespace, folder: Path) -> None:
    path = folder / "primary.db"
    db = create(path, {"acme": args.tickets, "birch": args.tickets // 3})
    print(f"{args.tickets + args.tickets // 3} tickets. Timings are from this machine.")
    show_queries(db, path, args.page, timings=True)
    db.close()


def ask(args: argparse.Namespace, folder: Path) -> None:
    create(folder / "primary.db").close()
    copy = folder / "copy.db"
    build_copy(folder / "primary.db", copy, args.tenant)
    for row in run_guarded(copy, args.sql):
        print(row)


def migrate(args: argparse.Namespace, folder: Path) -> None:
    db = create(folder / "primary.db")
    move = Migration(db)
    print("The one-step version: rename the column")
    trial = connect(folder / "trial.db")
    db.backup(trial)
    trial.execute("ALTER TABLE tickets RENAME COLUMN priority TO severity")
    try:
        trial.execute("SELECT priority FROM tickets")
    except sqlite3.OperationalError as exc:
        print(f"  the running app now fails with: {exc}")
    trial.close()
    print(f"\nExpand and contract, batches of {args.batch}")
    move.expand()
    done = 0
    while count := move.backfill_batch(args.batch):
        done += 1
        if done <= 3:
            print(f"  batch {done}: {count} rows")
    print(f"  {done} batches, phase {move.phase!r}, rows that disagree: {move.mismatches()}")
    move.contract()
    print(f"  phase {move.phase!r}")
    db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w30_data_architecture", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, run: Callable[..., None], text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text)
        command.set_defaults(run=run)
        return command

    add("demo", demo, "walk through all seven parts")
    timing = add("bench", bench, "query counts, plans and real timings at a size you choose")
    timing.add_argument("--tickets", type=int, default=3000)
    timing.add_argument("--page", type=int, default=25)
    move = add("migrate", migrate, "one-step rename against expand and contract")
    move.add_argument("--batch", type=int, default=500)
    question = add("ask", ask, "run your own SQL through the guard")
    question.add_argument("--tenant", choices=sorted(TENANTS), default="acme")
    question.add_argument("--sql", required=True)
    args = parser.parse_args(argv)
    if any(isinstance(v, int) and v < 1 for v in vars(args).values()):
        parser.error("numbers must be at least 1")
    with tempfile.TemporaryDirectory() as folder:
        try:
            args.run(args, Path(folder))
        except Exception as exc:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
