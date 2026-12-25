"""Command line entry point. Run `uv run python -m w24_cloud_contracts --help`."""

import argparse
import asyncio
import json
import sys
from functools import partial
from typing import get_args

from .contracts import (
    Capability,
    EmbedRequest,
    GenerateReply,
    Loss,
    ProviderError,
    Unsupported,
)
from .recordings import FIXTURES, PROVIDERS, connect, payload
from .suite import CHECKS, QUESTION, grounded_request, run_suite

SCENARIOS = tuple(json.loads((FIXTURES / "vertex.json").read_text()))


async def ask(provider: str, scenario: str) -> GenerateReply:
    model = connect(provider, scenario)
    return await model.generate(grounded_request(model) if scenario == "grounded" else QUESTION)


def matrix() -> None:
    models = [connect(provider) for provider in PROVIDERS]
    print(f"{'Capability of these adapters':32}" + "".join(f"{m.name:>9}" for m in models))
    for capability in get_args(Capability):
        cells = "".join(f"{'yes' if capability in m.capabilities else '-':>9}" for m in models)
        print(f"  {capability:30}{cells}")


async def losses() -> None:
    print("Lost in translation, over all recorded scenarios")
    for provider in PROVIDERS:
        found: dict[Loss, None] = {}
        for scenario in SCENARIOS:
            try:
                found |= dict.fromkeys((await ask(provider, scenario)).losses)
            except ProviderError:
                continue
        embedded = await connect(provider).embed(EmbedRequest(texts=("a",), task="query"))
        for loss in dict.fromkeys([*found, *embedded.losses]):
            print(f"  {provider:8} {loss.field:26}{loss.reason}")


async def demo() -> None:
    print("Hand-written payloads in the documented shapes. No cloud service was called.\n")
    print(f"{'Scenario':19}{'Provider':10}{'Finish':10}{'Provider said':24}Text or error")
    for scenario in SCENARIOS:
        for provider in PROVIDERS:
            try:
                r = await ask(provider, scenario)
                cells = f"{r.finish:10}{r.provider_finish:24}{r.text or '(none)'}"
            except ProviderError as exc:
                cells = f"{'error':10}{'':24}{exc.kind}{', retry' if exc.retryable else ''}"
            print(f"{scenario:19}{provider:10}{cells}")
    print("\nCitations")
    for provider in PROVIDERS:
        for c in (await ask(provider, "grounded")).citations:
            print(f"  {provider:8} characters {c.start}-{c.end}, {c.title}, quote: {c.quote}")
    print()
    matrix()
    print()
    await losses()
    print("\nContract suite")
    for provider in PROVIDERS:
        results = await run_suite(partial(connect, provider))
        print(f"  {provider:8} {sum(r.passed for r in results)}/{len(CHECKS)} checks pass")


async def translate(provider: str, scenario: str) -> None:
    model = connect(provider, scenario)
    request = grounded_request(model) if scenario == "grounded" else QUESTION
    # Both adapters expose the body they would send, which makes them easy to compare.
    print("--- request body ---")
    print(json.dumps(model.body(request), indent=2, ensure_ascii=False))
    print("--- recorded reply ---")
    print(json.dumps(payload(provider, scenario)[1], indent=2, ensure_ascii=False))
    print("--- neutral reply ---")
    print((await model.generate(request)).model_dump_json(indent=2))


async def embed(texts: int, batches: list[int], dimensions: int) -> None:
    request = EmbedRequest(
        texts=tuple(f"text {n}" for n in range(texts)), task="document", dimensions=dimensions
    )
    for batch in batches:
        reply = await connect("vertex", batch=batch).embed(request)
        print(f"vertex   batch {batch:>3}: {reply.calls:>4} calls for {texts} texts")
    reply = await connect("bedrock").embed(request)
    print(f"bedrock  one each : {reply.calls:>4} calls for {texts} texts")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w24_cloud_contracts", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run every scenario through both adapters")
    commands.add_parser("suite", help="show each contract check")
    show = commands.add_parser("translate", help="show both sides of one translation")
    show.add_argument("provider", choices=PROVIDERS)
    show.add_argument("--scenario", choices=SCENARIOS, default="grounded")
    vectors = commands.add_parser("embed", help="count calls for different batch sizes")
    vectors.add_argument("--texts", type=int, default=100)
    vectors.add_argument("--batch", type=int, nargs="+", default=[1, 5])
    vectors.add_argument("--dimensions", type=int, default=256)
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            asyncio.run(demo())
        elif args.command == "translate":
            asyncio.run(translate(args.provider, args.scenario))
        elif args.command == "embed":
            asyncio.run(embed(args.texts, args.batch, args.dimensions))
        else:
            passed = True
            for provider in PROVIDERS:
                print(provider)
                for r in asyncio.run(run_suite(partial(connect, provider))):
                    passed &= r.passed
                    print(f"  {'pass' if r.passed else 'FAIL'}  {r.name} {r.detail}".rstrip())
            return 0 if passed else 1
    except (ProviderError, Unsupported, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
