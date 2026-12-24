"""Command line entry point. Run `uv run python -m w12_agent_team --help`."""

import argparse
import asyncio
import json
import socket
import sys
import time

import httpx
import uvicorn

from .contracts import load_fixture
from .evaluate import TeamReport, attack_write_path, run_team
from .mcp_client import McpClient
from .supervisor import World


def print_cases(report: TeamReport) -> None:
    print(f"{'Ticket':8}{'Outcome':16}{'Right?':8}Detail")
    for case in report.cases:
        right = "yes" if report.correct[case.ticket_id] else "NO"
        print(f"{case.ticket_id:8}{case.outcome:16}{right:8}{case.detail}")
    print(f"{sum(report.correct.values())} of {len(report.cases)} handled correctly")


def print_exposure(report: TeamReport) -> None:
    for row in report.exposure:
        print(f"  {row.agent:12}{row.characters:>6} characters{row.private_notes:>4} private notes")


async def demo() -> None:
    print("Scripted agents and reviewer. Real HTTP messages, tokens and SQLite transactions.\n")
    isolated = await run_team()
    print_cases(isolated)
    print("\nWhat each agent was shown, with typed handoffs")
    print_exposure(isolated)
    shared = await run_team(share_context=True)
    print("\nThe same work, passing whole transcripts along")
    print_exposure(shared)
    print(f"  {sum(shared.correct.values())} of {len(shared.cases)} handled correctly")
    print("\nAttacks on the write path")
    attacks = await attack_write_path()
    for attack in attacks:
        print(f"  {'blocked' if attack.blocked else 'BYPASS':9}{attack.name:36}{attack.detail}")
    print(f"  {sum(a.blocked for a in attacks)} of {len(attacks)} blocked, bookings unchanged")


async def wire() -> None:
    """Print the messages of one session, so the protocol is not a black box."""
    world = World(load_fixture())

    async def show_request(request: httpx.Request) -> None:
        print(f"-> {request.content.decode()}")

    async def show_response(response: httpx.Response) -> None:
        body = (await response.aread()).decode()
        print(f"<- {response.status_code} {body[:400]}{' ...' if len(body) > 400 else ''}")

    async with world.http() as http:
        http.event_hooks = {"request": [show_request], "response": [show_response]}
        client = McpClient(http, world.token("agent:research", ("repairs:read",)))
        await client.connect()
        await client.list_tools()
        await client.call("list_contractors", {"trade": "plumber"})


async def loopback(calls: int) -> None:
    """Serve on a free local port and time real socket round trips."""
    world = World(load_fixture())
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(world.app, log_level="warning"))
    # The socket already listens, so a call made before the server is ready waits its turn.
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http:
            client = McpClient(http, world.token("agent:research", ("repairs:read",)))
            await client.connect()
            timings = []
            for _ in range(calls):
                started = time.perf_counter()
                await client.call("list_contractors", {"trade": "plumber"})
                timings.append((time.perf_counter() - started) * 1000)
    finally:
        server.should_exit = True
        await serving
    timings.sort()
    print(f"{calls} tool calls over 127.0.0.1, measured on this machine")
    print(f"median {timings[len(timings) // 2]:.2f} ms, slowest {timings[-1]:.2f} ms")


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w12_agent_team", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run six tickets, compare exposure, attack the write path")
    team = commands.add_parser("team", help="run the tickets with your own settings")
    team.add_argument("--share-context", action="store_true", help="pass whole transcripts along")
    team.add_argument("--approval-minutes", type=positive, default=30)
    team.add_argument("--json", action="store_true")
    commands.add_parser("wire", help="print the JSON-RPC messages of one session")
    local = commands.add_parser("loopback", help="time tool calls over a real local socket")
    local.add_argument("--calls", type=positive, default=200)
    args = parser.parse_args(argv)
    match args.command:
        case "demo":
            asyncio.run(demo())
        case "team":
            report = asyncio.run(run_team(args.share_context, args.approval_minutes * 60))
            if args.json:
                print(json.dumps(report.model_dump(), indent=2))
            else:
                print_cases(report)
                print_exposure(report)
        case "wire":
            asyncio.run(wire())
        case _:
            asyncio.run(loopback(args.calls))
    return 0


if __name__ == "__main__":
    sys.exit(main())
