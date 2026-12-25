"""Command line entry point. Run `uv run python -m w33_control_plane --help`."""

import argparse
import asyncio
import sys
from collections.abc import Callable
from typing import Any

from .attacks import ATTACKS, REFUND, World, attack
from .exchange import PASS_SECONDS, actors
from .sbom import installed, load, review
from .sdk import ToolError
from .threats import FIXTURES, load_model
from .tokens import Denied


def show_run(cents: int) -> None:
    async def go() -> None:
        world = World()
        arguments: dict[str, Any] = {"order_id": "ORD-1", "cents": cents}
        try:
            async with world.client() as client:
                result = await client.call("refund_order", arguments, idempotency_key="case-7")
            print(f"  refunded {result['cents']} cents as {result['refund']}")
        except Denied as exc:
            print(f"  no pass was issued: {exc}")
        except ToolError as exc:
            print(f"  the tool server refused: {exc}")
        for token in world.payments.state.seen:
            claims = world.control.keys.verify(token.split()[1], "payments", world.now)
            print(f"  payments saw a pass for {claims['sub']} at {claims['tenant']}", end="")
            print(f", scope {claims['scope']}, through {' <- '.join(actors(claims))}")
        for entry in world.control.log:
            print(f"  log: {'allow' if entry.allowed else 'DENY '} {entry.action:14}{entry.reason}")

    asyncio.run(go())


def show_threats() -> int:
    model, through = load_model(), 0
    print(f"  {'':5}{'risk':>4}  {'threat':67}result")
    for threat in sorted(model.threats, key=lambda t: (-t.risk, t.id)):
        result = attack(threat.attack) if threat.attack else f"accepted: {threat.accepted_by}"
        through += result is None
        mark = "high" if threat.high else ""
        print(f"  {threat.id:5}{threat.risk:>2} {mark:5}{threat.story:67}{result or 'GOT THROUGH'}")
    gaps = model.gaps(set(ATTACKS))
    print(
        f"  {len(model.crossings())} flows cross a trust boundary, gaps in the model: {len(gaps)}"
    )
    return through + len(gaps)


def show_sbom() -> None:
    findings = review(load(FIXTURES / "sbom.json"), load(FIXTURES / "advisories.json"))
    for finding in findings:
        print(
            f"  {'BLOCK ' if finding.blocks else 'review'} {finding.component:18}{finding.problem}"
        )


def demo(_: argparse.Namespace) -> int:
    print("An agent works for Ana at Acme. Invented companies, real signatures and checks.\n")
    print("1. A refund of 1,000 cents, from the agent through the tool server to payments")
    show_run(REFUND[1]["cents"])
    print("\n2. The same agent asks for 50,000 cents")
    show_run(50_000)
    print("\n3. Rotating the signing key")
    world = World()
    token = world.ask("read_order", {"order_id": "ORD-1"}).reveal()
    for moment, step in (("before", 0), ("right after", 1), ("a minute later", PASS_SECONDS)):
        if step == 1:
            world.control.keys.rotate(world.now, overlap=3600)
        world.now += step
        try:
            world.control.keys.verify(token, "support-tools", world.now)
            print(f"  {moment:16}old pass accepted")
        except Denied as exc:
            print(f"  {moment:16}old pass refused, {exc}")
    print("\n4. The threat model, with every attack run against the real code")
    failures = show_threats()
    print("\n5. Checking a bill of materials (invented packages)")
    show_sbom()
    return 1 if failures else 0


def threats(args: argparse.Namespace) -> int:
    if not args.id:
        return 1 if show_threats() else 0
    threat = next((t for t in load_model().threats if t.id == args.id.upper()), None)
    if threat is None:
        print(f"no threat called {args.id}", file=sys.stderr)
        return 1
    result = attack(threat.attack) if threat.attack else "not tested"
    print(f"{threat.id} ({threat.stride}, risk {threat.risk})\n  story   {threat.story}")
    print(f"  answer  {threat.answer}\n  attack  {result or 'GOT THROUGH'}")
    return 0 if result else 1


def refund(args: argparse.Namespace) -> int:
    show_run(args.cents)
    return 0


def sbom(args: argparse.Namespace) -> int:
    bom = installed(args.package)
    print(f"{args.package} and what it needs, as installed here (licences as declared)")
    for part in bom["components"]:
        print(f"  {part['name']:24}{part['version']:12}{part['licenses'][0]['license']['id']}")
    findings = review(bom, {}, need_hash=False)
    print(f"{len(bom['components'])} packages, {len(findings)} to look at")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w33_control_plane", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, run: Callable[..., int], text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text)
        command.set_defaults(run=run)
        return command

    add("demo", demo, "walk through all five parts")
    add("threats", threats, "run the attacks").add_argument("--id", help="for example T09")
    amount = add("refund", refund, "send a refund of your own through the chain")
    amount.add_argument("--cents", type=int, default=1000)
    package = add("sbom", sbom, "describe a package that is installed here")
    package.add_argument("--package", default="httpx")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
