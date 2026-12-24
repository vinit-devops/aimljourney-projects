"""Command line entry point. Run `uv run python -m w03_model_harness --help`."""

import argparse
import asyncio
import sys

import httpx
import numpy as np

from .adapters import OllamaAdapter, fake_providers
from .capabilities import NEEDS, gaps, load_claims, probe_schema
from .contracts import Provider, Request, load_tickets
from .errors import POLICIES
from .evaluate import Run, Scored, compare, evaluate
from .router import route
from .runner import triage


def configurations(repair: bool = True) -> dict[str, Run]:
    providers = fake_providers()

    def direct(provider: Provider) -> Run:
        return lambda t: triage(provider, t.id, t.text, repair)

    runs = {name: direct(p) for name, p in providers.items()}
    runs["router"] = lambda t: route(providers["cedar"], providers["aster"], t.id, t.text)
    return runs


def print_scores(runs: dict[str, list[Scored]]) -> None:
    print(f"{'':8}{'correct':>9}{'plain':>7}{'tricky':>8}{'rejected':>10}{'repaired':>10}", end="")
    print(f"{'no answer':>11}{'median':>8}{'p95':>7}{'USD per 1,000':>15}")
    for name, scored in runs.items():
        parts = [[s.correct for s in scored if s.ticket.slice == x] for x in ("plain", "tricky")]
        outcomes = [s.outcome for s in scored]
        middle, tail = np.percentile([o.seconds for o in outcomes], [50, 95])
        print(
            f"{name:8}{f'{sum(s.correct for s in scored)}/{len(scored)}':>9}"
            f"{np.mean(parts[0]):>7.0%}{np.mean(parts[1]):>8.0%}"
            f"{sum(bool(o.rejections) for o in outcomes):>10}"
            f"{sum(o.repaired for o in outcomes):>10}"
            f"{sum(o.answer is None for o in outcomes):>11}{middle:>7.2f}s{tail:>6.2f}s"
            f"{1000 * float(np.mean([o.usd for o in outcomes])):>15.3f}"
        )


def print_comparison(runs: dict[str, list[Scored]], a: str, b: str) -> None:
    c = compare(runs[a], runs[b])
    q, s, u = c["correct"], c["seconds"], c["usd"]
    print(
        f"{b + ' minus ' + a:21}"
        f"correct {q.mean:+.0%} [{q.low:+.0%}, {q.high:+.0%}]{'' if q.clear else ' unclear'}   "
        f"seconds {s.mean:+.2f} [{s.low:+.2f}, {s.high:+.2f}]   "
        f"USD/1,000 {1000 * u.mean:+.2f}"
    )


async def demo() -> None:
    tickets, providers, claims = load_tickets(), fake_providers(), load_claims()
    print(
        f"{len(tickets)} labelled tickets. Rule-based stand-ins, simulated time, example prices\n"
    )
    print("1. Capability claims, then a probe that tries to break the schema")
    for name, provider in providers.items():
        missing = gaps(claims[name], ("strict_schema", "eu_region"))
        print(f"  {name:7}gaps on paper: {'; '.join(missing) or 'none'}")
        broken = await probe_schema(provider)
        print(f"  {'':7}probe: {broken[0] if broken else 'kept the schema'}")
    print("\n2. One stream, three wire formats, one result")
    request = Request(request_id="stream", text="Where is parcel PW1042?")
    for name, provider in providers.items():
        pieces = [p async for p in provider.stream(request)]
        print(f"  {name:7}{len(pieces):>2} pieces  {''.join(pieces)}")
    runs = {n: await evaluate(tickets, run) for n, run in configurations().items()}
    print("\n3. Scores")
    print_scores(runs)
    print("\n4. Paired differences with 95% bootstrap intervals")
    for a, b in (("aster", "birch"), ("aster", "cedar"), ("aster", "router"), ("birch", "router")):
        print_comparison(runs, a, b)
    print("\n5. What went wrong")
    for name in ("aster", "birch"):
        for s in [s for s in runs[name] if not s.correct][:4]:
            print(f"  {name:6}{s.ticket.id}  {'; '.join(s.wrong_fields)}")
    for s in [s for s in runs["cedar"] if s.outcome.answer is None][:3]:
        print(f"  cedar {s.ticket.id}  {s.wrong_fields[0]} after {s.outcome.calls} calls")


async def failures(name: str) -> None:
    for s in await evaluate(load_tickets(), configurations()[name]):
        if not s.correct or s.outcome.rejections:
            verdict = "; ".join(s.wrong_fields) or "correct after repair or fallback"
            print(f"{s.ticket.id} [{s.ticket.slice}] {s.ticket.text}")
            print(f"    {' then '.join(s.outcome.path)}, {s.outcome.calls} calls: {verdict}")
            for problem in s.outcome.rejections:
                print(f"    rejected: {problem}")


async def ollama(model: str, url: str, limit: int) -> int:
    async with httpx.AsyncClient(base_url=url, timeout=120) as http:
        provider = OllamaAdapter(model, http)
        scored = await evaluate(load_tickets()[:limit], lambda t: triage(provider, t.id, t.text))
    if all(s.outcome.calls and s.outcome.error == "overloaded" for s in scored):
        print(f"No model answered at {url}. Is Ollama running?", file=sys.stderr)
        return 1
    print_scores({"ollama": scored})
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w03_model_harness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the whole comparison")
    score = commands.add_parser("score", help="print only the score table")
    score.add_argument("--no-repair", action="store_true")
    needs = commands.add_parser("shortlist", help="apply hard capability gates")
    needs.add_argument("--needs", default="strict_schema,eu_region")
    commands.add_parser("errors", help="print the error policy table")
    why = commands.add_parser("failures", help="show every mistake one configuration makes")
    why.add_argument("name", choices=["aster", "birch", "cedar", "router"])
    local = commands.add_parser("ollama", help="score a model on your own Ollama server")
    local.add_argument("--model", required=True)
    local.add_argument("--url", default="http://localhost:11434")
    local.add_argument("--limit", type=int, default=36)
    args = parser.parse_args(argv)
    match args.command:
        case "demo":
            asyncio.run(demo())
        case "score":
            runs = configurations(repair=not args.no_repair)
            tickets = load_tickets()

            async def every() -> dict[str, list[Scored]]:
                return {n: await evaluate(tickets, run) for n, run in runs.items()}

            print_scores(asyncio.run(every()))
        case "shortlist":
            wanted = args.needs.split(",")
            if unknown := set(wanted) - set(NEEDS):
                print(f"Unknown needs: {', '.join(sorted(unknown))}", file=sys.stderr)
                return 2
            for name, claims in load_claims().items():
                missing = gaps(claims, wanted)
                print(f"{name:7}{'REJECT ' + '; '.join(missing) if missing else 'keep'}")
        case "errors":
            print(f"{'Class':17}{'retries':>8}{'fallback':>10}  owner")
            for kind, p in POLICIES.items():
                print(f"{kind:17}{p.retries:>8}{'yes' if p.fallback else 'no':>10}  {p.owner}")
        case "failures":
            asyncio.run(failures(args.name))
        case _:
            return asyncio.run(ollama(args.model, args.url, args.limit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
