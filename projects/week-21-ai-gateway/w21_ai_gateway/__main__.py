"""Command line entry point. Run `uv run python -m w21_ai_gateway --help`."""

import argparse
import asyncio
import json
import sys

import httpx

from .contracts import ChatRequest, Message
from .gateway import Job
from .lab import Lab, burst, lab

PROMPT = [Message(role="user", content="Can I return a lamp?")]


def dollars(nanodollars: int) -> str:
    return f"${nanodollars / 1e9:.6f}"


def describe(response: httpx.Response) -> str:
    if response.headers["content-type"].startswith("text/event-stream"):
        kinds = [x.removeprefix("event: ") for x in response.text.splitlines() if "event: " in x]
        return f"200 stream: {kinds.count('piece')} pieces, then {kinds[-1]}"
    body = response.json()
    if response.is_success:
        cost = dollars(body["usage"]["cost_nanodollars"])
        source = "own model" if "own model" in body["text"] else "managed model"
        return f"200 from {body['served_from']} ({source}), {cost}"
    return f"{response.status_code} {body['error']['code']}: {body['error']['message']}"


def show(label: str, setup: Lab, response: httpx.Response, before: tuple[int, int]) -> None:
    managed, own = setup.managed.calls - before[0], setup.own.calls - before[1]
    print(f"{label}\n    {describe(response)}\n    calls: managed {managed}, own {own}")


async def failures() -> None:
    async with lab() as setup:

        async def step(label: str, tenant: str = "northwind", stream: bool = False) -> None:
            before = (setup.managed.calls, setup.own.calls)
            show(label, setup, await setup.chat(tenant, stream=stream), before)

        await step("no fault")
        setup.script(["unavailable"])
        await step("1. managed path answers 503")
        setup.script(["hang"])
        await step("2. managed path accepts the call and says nothing")
        setup.script(["reject"])
        await step("3. managed path rejects the content")
        setup.script(["break"])
        await step("4. connection lost after three words, client is streaming", stream=True)
        setup.script(["break"])
        await step("5. the same loss, client waits for the full answer")
        setup.script(["unavailable"])
        await step("6. a third failure in a row opens the circuit")
        await step("   the next request does not call the managed path")
        setup.clock.now += 31
        await step("   31 seconds later, one request tests the managed path")
        setup.script(["unavailable"], ["unavailable"])
        await step("7. both paths down")
        setup.script([], ["unavailable"])
        await step("8. own path down for a tenant whose data must stay", "clinic")

        gateway = setup.gateway
        tenant = gateway.platform.tenants[0]
        before = sum(gateway.ledger.usage(tenant.name).values())
        job = gateway.admit(tenant, ChatRequest(model="support-chat", messages=PROMPT), None)
        if isinstance(job, Job):
            events = gateway.events(job, live=True)
            for _ in range(2):
                await anext(events)
            await events.aclose()
        after = gateway.ledger.usage(tenant.name)
        print("9. client hangs up after two pieces")
        print(f"    charged {dollars(sum(after.values()) - before)} as an estimate")
        print(f"    still held: {after.get('held', 0)}")


async def compare_burst(requests: int, budget: int, tokens: int) -> None:
    for reserve in (False, True):
        result = await burst(requests, budget, tokens, reserve)
        verdict = "OVER BUDGET" if result.spent > result.budget else "within budget"
        print(
            f"  {'reserve first' if reserve else 'only check':14}{result.accepted:>3} accepted,"
            f"{result.refused:>3} refused, spent {dollars(result.spent)} of"
            f" {dollars(budget)}: {verdict}"
        )


async def sharing() -> None:
    async with lab() as setup:
        for tenant in ("northwind", "northwind", "clinic"):
            print(f"  {tenant:10}{describe(await setup.chat(tenant, allow_cache=True))}")
        for label, tokens in (("same key", 100), ("same key", 100), ("changed body", 50)):
            response = await setup.chat(key="order-17", max_output_tokens=tokens)
            print(f"  {label:13}{describe(response)}")


async def catalog(tenant: str) -> int:
    async with lab() as setup:
        headers = {"Authorization": f"Bearer demo-key-{tenant}"}
        response = await setup.client.get("/v1/catalog", headers=headers)
    print(json.dumps(response.json(), indent=2))
    return 0 if response.is_success else 1


async def demo() -> None:
    print("FAKE MODELS and example prices. The gateway, HTTP layer and SQLite ledger are real.\n")
    await failures()
    print("\nThirty requests at the same moment, budget for about nine")
    await compare_burst(30, 200_000, 20)
    print("\nCache and idempotency")
    await sharing()


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w21_ai_gateway", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="failures, budget race, cache and idempotency")
    commands.add_parser("failures", help="only the nine failure injections")
    race = commands.add_parser("burst", help="many requests against one small budget")
    race.add_argument("--requests", type=positive, default=30)
    race.add_argument("--budget", type=positive, default=200_000, help="in nanodollars")
    race.add_argument("--max-tokens", type=positive, default=20)
    listing = commands.add_parser("catalog", help="what one tenant sees")
    listing.add_argument("--tenant", default="northwind")
    args = parser.parse_args(argv)
    if args.command == "catalog":
        return asyncio.run(catalog(args.tenant))
    if args.command == "burst":
        asyncio.run(compare_burst(args.requests, args.budget, args.max_tokens))
    else:
        asyncio.run(demo() if args.command == "demo" else failures())
    return 0


if __name__ == "__main__":
    sys.exit(main())
