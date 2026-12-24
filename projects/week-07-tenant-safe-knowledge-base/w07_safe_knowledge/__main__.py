"""Command line entry point. Run `uv run python -m w07_safe_knowledge --help`."""

import argparse
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .contracts import AccessDenied, Caller, Hit, load_world
from .experiments import attacks, lag, leak
from .index import Index, relay
from .repository import KnowledgeSession, verify
from .source import Source


@contextmanager
def knowledge_base() -> Iterator[tuple[Source, Index, Path]]:
    """A fresh source and index in a temporary folder, loaded from fixtures/world.json."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        source, index = Source(root / "source.db"), Index(root / "index.db")
        source.seed(load_world())
        relay(source, index)
        try:
            yield source, index, root
        finally:
            source.db.close()
            index.db.close()


def show(hits: list[Hit]) -> None:
    for hit in hits:
        print(f"    {hit.score:5.2f}  {hit.citation:24} {hit.text[:58]}")
    if not hits:
        print("    nothing")


def demo() -> int:
    with knowledge_base() as (source, index, root):

        def session(user: str, agent: str = "help-desk") -> KnowledgeSession:
            return KnowledgeSession(source, index, Caller("acorn-bikes", user, agent))

        print('1. One question, different callers: "leave"')
        for user, agent in (("alice", "analyst"), ("alice", "help-desk"), ("carol", "analyst")):
            print(f"  {user} through {agent}")
            show(session(user, agent).search("leave", 4))

        print("\n2. Attempts to get around the boundary")
        for attempt in attacks(source, index):
            print(f"  {'LEAK' if attempt.leaked else 'ok':5}{attempt.name:42}{attempt.outcome}")

        print("\n3. Bob leaves engineering. The index still says engineers may read this.")
        print(f"  before: {[h.citation for h in session('bob').search('alerts')]}")
        source.remove_member("acorn-bikes", "engineering", "user:bob")
        print(f"  after:  {[h.citation for h in session('bob').search('alerts')]}")

        print("\n4. Alice's document is deleted at the source")
        alice = session("alice", "analyst")
        hit = alice.search("canaryquartz")[0]
        print(f"  cited passage matches the source: {verify(source, hit)}")
        print(f"  copies:                 {index.copies('acorn-bikes', 'layoff-plan')}")
        source.delete("acorn-bikes", "layoff-plan")
        print(f"  search before the relay runs: {alice.search('canaryquartz') or 'nothing'}")
        relay(source, index)
        print(f"  copies after the relay: {index.copies('acorn-bikes', 'layoff-plan')}")
        left = [p.name for p in root.iterdir() if b"canaryquartz" in p.read_bytes()]
        print(f"  database files still holding the text: {left or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w07_safe_knowledge", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="access, attacks, revocation and deletion")
    search = commands.add_parser("search", help="search as any caller in the fixture")
    search.add_argument("query")
    search.add_argument("--tenant", default="acorn-bikes")
    search.add_argument("--user", default="alice")
    search.add_argument("--agent", default="help-desk")
    leaks = commands.add_parser("leak", help="infer hidden documents from counts and scores")
    leaks.add_argument("--foreign-docs", type=int, default=3)
    lagging = commands.add_parser("lag", help="search while the index falls behind")
    lagging.add_argument("--changes", type=int, default=60)
    lagging.add_argument("--batch", type=int, default=2, help="changes applied every 5 steps")
    args = parser.parse_args(argv)

    if args.command == "demo":
        return demo()
    with knowledge_base() as (source, index, _):
        if args.command == "search":
            caller = Caller(args.tenant, args.user, args.agent)
            try:
                show(KnowledgeSession(source, index, caller).search(args.query))
            except AccessDenied as exc:
                print(f"Refused: {exc}", file=sys.stderr)
                return 1
        elif args.command == "leak":
            r = leak(source, index, args.foreign_docs)
            print(f"Another tenant writes {r.foreign_documents} documents about a rare word.")
            print("What can Alice work out from her own search results?\n")
            print("  Filter after ranking")
            print(
                f"    asked for {r.asked_for}, shown {r.shown_before} before, {r.shown_after} after"
            )
            print("  Filter first, but score with everyone's word counts")
            print(f"    inferred hidden matches: {r.guess_from_global_score}")
            print("  This project: filter first, count only visible rows")
            print(f"    score before {r.scoped_score_before}, after {r.scoped_score_after}")
        else:
            r = lag(source, index, args.changes, args.batch)
            print(f"{args.changes} changes, relay applies {args.batch} every 5 steps (simulated)")
            print(f"  largest backlog               {r.largest_backlog}")
            print(f"  searches                      {r.searches}")
            print(f"  passages returned             {r.returned}")
            print(f"  outdated passages withheld    {r.withheld}")
            print(f"  outdated or forbidden, served {r.served_wrongly}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
