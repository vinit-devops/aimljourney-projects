"""Command line entry point. Run `uv run python -m w26_search_identity --help`."""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable

import httpx

from .agent import AzureStyleSearch, Query
from .evaluate import World, evaluate, load_world
from .identity import AGENT_API, SEARCH_AUDIENCE
from .odata import build_filter, naive_filter
from .tokens import Rejected

INJECTION = "travel' or category ne 'x"
PARTS = [
    ("Checking issuer, audience, expiry", "portable", "any OpenID Connect provider"),
    ("Scope and app role claim names", "Entra", "scp, roles, tid, oid"),
    ("On-behalf-of request", "Entra", "RFC 7523 grant type, plus requested_token_use"),
    ("Group ids decide what you see", "portable", "any store with a filter"),
    ("Filter language", "Azure AI Search", "OData with search.in"),
    ("Hybrid request and @search.score", "Azure AI Search", "field names, api-version"),
    ("Reciprocal rank fusion", "portable", "a formula"),
    ("Approval bound to exact arguments", "portable", "your own code"),
]


def attempt(label: str, action: Callable[[], object]) -> None:
    try:
        print(f"  {label:44}allowed: {action()}")
    except Rejected as exc:
        print(f"  {label:44}rejected: {exc}")


async def try_ask(world: World, label: str, token: str) -> None:
    try:
        hits = await world.agent().ask(token, "travel hotel limit")
        print(f"  {label:44}allowed: {', '.join(h.id for h in hits)}")
    except Rejected as exc:
        print(f"  {label:44}rejected: {exc}")


async def show_injection(world: World, user: str, category: str) -> None:
    print(f"Category from the user: {category}")
    for name, builder in (("pasted text", naive_filter), ("built filter", build_filter)):
        agent = world.agent(make_filter=builder)
        try:
            hits = await agent.ask(world.token(user), "salary bands and dismissal", category)
        except httpx.HTTPStatusError as exc:
            print(f"  {name:14}the service answered {exc.response.status_code}")
            continue
        leaked = [h.id for h in hits if not world.may_read(user, h.id)]
        print(f"  {name:14}{len(hits)} hits, {len(leaked)} not allowed {leaked or ''}".rstrip())


def show_approval(world: World) -> None:
    agent = world.agent()
    maya, omar = world.token("maya", roles=["Share.Approve"]), world.token("omar")
    boss = world.token("lena", roles=["Share.Approve"])
    number = agent.propose(maya, "share_document", {"id": "travel-1", "to": "partner@example.com"})
    proposal = agent.proposals[number]
    attempt("run before approval", lambda: agent.execute(number))
    attempt("asker approves herself", lambda: agent.approve(maya, number, proposal.digest))
    attempt("colleague without the role", lambda: agent.approve(omar, number, proposal.digest))
    agent.approve(boss, number, proposal.digest)
    proposal.arguments["to"] = "elsewhere@example.com"
    attempt("recipient changed after approval", lambda: agent.execute(number))
    proposal.arguments["to"] = "partner@example.com"
    agent.execute(number)
    attempt("run a second time", lambda: agent.execute(number))
    print(f"  documents shared: {len(agent.shared)}")


async def demo(world: World) -> None:
    provider = world.provider
    print("Who may call the agent? Test tokens, signed locally\n")
    late = world.token("maya", nbf=provider.now - 9000, exp=provider.now - 5400)
    await try_ask(world, "maya, signed in", world.token("maya"))
    await try_ask(world, "token issued for the search service",
                  provider.issue(SEARCH_AUDIENCE, "maya", scp="Docs.Ask"))  # fmt: skip
    await try_ask(world, "token from another tenant", world.token("maya", tid="other"))
    await try_ask(world, "expired token", late)
    await try_ask(world, "signed in, scope not granted", world.token("maya", scp="Profile.Read"))
    job = provider.issue(AGENT_API, "nightly", roles=["Index.Rebuild"])
    await try_ask(world, "nightly job asks a question", job)
    agent = world.agent()
    attempt("nightly job rebuilds the index", lambda: agent.rebuild_index(job))
    fake = world.token("maya", scp="Docs.Ask Index.Rebuild")
    attempt("user with a scope of the same name", lambda: agent.rebuild_index(fake))
    print("\nCan a user widen the filter? maya is not in the HR group")
    await show_injection(world, "maya", INJECTION)
    print("\nSharing a document needs a second person")
    show_approval(world)
    print(f"\nRetrieval, {len(world.questions)} questions, top 3, toy vectors")
    for mode in ("preFilter", "postFilter"):
        report = await evaluate(world, mode)
        counts = f"found {report.found} of {report.asked}, {report.returned} results"
        print(f"  {mode:12}{counts}, {report.leaks} leaked")
        for miss in report.misses:
            print(f"    missed  {miss}")
    print("\nWhat would you rewrite for another provider?")
    for part, where, note in PARTS:
        print(f"  {part:36}{where:17}{note}")


def show_request(world: World, user: str, text: str, category: str | None) -> None:
    port = world.agent().search
    if isinstance(port, AzureStyleSearch):
        body = port.body(Query(text, tuple(world.users[user]), category))
        vectors = body["vectorQueries"]
        if isinstance(vectors, list):
            vectors[0]["vector"] = f"[{len(vectors[0]['vector'])} numbers]"
        print(json.dumps(body, indent=2))


def main(argv: list[str] | None = None) -> int:
    world = load_world()
    parser = argparse.ArgumentParser(prog="w26_search_identity", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="tokens, injection, approval and evaluation")
    for name, text in {
        "ask": "search as one of the users",
        "request": "print the request body that would be sent",
        "inject": "try your own category text against both filter builders",
    }.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("--user", choices=sorted(world.users), default="maya")
        command.add_argument("--text", default="hotel limit")
        command.add_argument("--category", default=INJECTION if name == "inject" else None)
    args = parser.parse_args(argv)
    if args.command == "demo":
        asyncio.run(demo(world))
    elif args.command == "ask":
        token = world.token(args.user)
        for hit in asyncio.run(world.agent().ask(token, args.text, args.category)):
            print(f"{hit.id:14}{hit.title}")
    elif args.command == "request":
        show_request(world, args.user, args.text, args.category)
    else:
        asyncio.run(show_injection(world, args.user, args.category))
    return 0


if __name__ == "__main__":
    sys.exit(main())
