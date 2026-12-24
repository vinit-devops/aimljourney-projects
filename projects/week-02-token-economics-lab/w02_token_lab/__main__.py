"""Command line entry point. Run `uv run python -m w02_token_lab --help`."""

import argparse
import asyncio
import json
import sys
import time

import httpx
import numpy as np

from .attention import TinyTransformer, generate
from .client import Limits, ModelClient, ModelError, surviving_tasks
from .economics import PROFILES, build_prompts, cost_usd, count, measure, simulate_arrivals
from .sampling import EXAMPLE_LOGITS, draw, probabilities
from .server import SCENARIOS, scripted_server
from .tokenizer import FIXTURES, train_on_corpus


def show_tokens(merges: int, text: str | None) -> None:
    tokenizer = train_on_corpus(merges)
    if text is not None:
        pieces = tokenizer.pieces(text)
        print(f"{len(pieces)} tokens, {len(tokenizer.merges)} merges: " + "|".join(pieces))
        return
    samples = json.loads((FIXTURES / "prompts.json").read_text(encoding="utf-8"))["samples"]
    print(f"{'Text':16}{'characters':>12}{'bytes':>8}{'tokens':>8}{'chars/token':>13}")
    for name, sample in samples.items():
        size = len(tokenizer.encode(sample))
        ratio = len(sample) / size
        print(f"{name:16}{len(sample):>12}{len(sample.encode()):>8}{size:>8}{ratio:>13.2f}")


def show_cache(prompt_tokens: int, new_tokens: int) -> None:
    model = TinyTransformer()
    prompt = [int(i) for i in np.random.default_rng(1).integers(0, model.vocab, prompt_tokens)]
    plain = generate(model, prompt, new_tokens, use_cache=False)
    cached = generate(model, prompt, new_tokens, use_cache=True)
    gap = max(float(np.abs(a - b).max()) for a, b in zip(plain.logits, cached.logits, strict=True))
    print(f"{prompt_tokens} prompt tokens, {new_tokens} new tokens, counted multiplications")
    print(f"{'':12}{'read prompt':>14}{'write rest':>14}{'numbers kept':>14}")
    for name, run in (("no cache", plain), ("KV cache", cached)):
        print(
            f"{name:12}{run.prefill_multiplications:>14,}{run.decode_multiplications:>14,}"
            f"{run.cache_numbers:>14,}"
        )
    same = plain.tokens == cached.tokens and gap < 1e-9
    print(f"Same tokens, and scores equal to within 1e-9: {'yes' if same else 'NO'}")


def show_sampling(settings: list[tuple[float, float]], draws: int = 0, seed: int = 0) -> None:
    names = list(EXAMPLE_LOGITS)
    print("temperature  top-p" + "".join(f"{n:>9}" for n in names))
    for temperature, top_p in settings:
        p = probabilities(list(EXAMPLE_LOGITS.values()), temperature, top_p)
        cells = "".join(f"{f'{q:.1%}' if q else '-':>9}" for q in p)
        print(f"{temperature:>11g}{top_p:>7g}{cells}")
        if draws:
            counts = draw(names, p, draws, seed)
            print(f"{f'{draws:,} draws':>18}" + "".join(f"{counts[n]:>9,}" for n in names))


def show_costs(output_tokens: int, turns: int) -> None:
    header = f"{'Model':7}{'Prompt':20}{'input':>7}{'TTFT':>8}{'total':>8}{'cost':>11}"
    print(header + f"{'cached':>9}{'TTFT':>8}{'cost':>11}")
    for profile in PROFILES:
        tokenizer = train_on_corpus(profile.merges)
        for prompt in build_prompts(turns):
            cold = count(prompt, tokenizer, output_tokens, cached=False)
            warm = count(prompt, tokenizer, output_tokens, cached=True)
            time_cold = measure(simulate_arrivals(cold, profile))
            time_warm = measure(simulate_arrivals(warm, profile))
            print(
                f"{profile.name:7}{prompt.name:20}{cold.input:>7,}{time_cold.ttft:>7.2f}s"
                f"{time_cold.total:>7.2f}s{f'${cost_usd(cold, profile):.6f}':>11}"
                f"{warm.cached_input:>9,}{time_warm.ttft:>7.2f}s"
                f"{f'${cost_usd(warm, profile):.6f}':>11}"
            )


async def run_scenario(name: str, limits: Limits, stop_after: int | None = None) -> str:
    """Play one scripted reply and say what the client saw and whether anything leaked."""
    tasks_before = asyncio.all_tasks()
    async with scripted_server() as (url, _), httpx.AsyncClient(base_url=url) as http:
        received = 0
        try:
            async with ModelClient(http, limits).stream(f"/{name}") as stream:
                async for _ in stream:
                    received += 1
                    if received == stop_after:
                        break
            outcome = "finished" if stream.finished else "reader left early"
        except ModelError as exc:
            retry = "retry" if exc.retryable else "do not retry"
            outcome = f"{type(exc).__name__}: {exc} ({retry})"
    # Counted after the server has closed, so any task still alive belongs to the client.
    leaked = len(await surviving_tasks(tasks_before))
    return f"{name:12}{received:>3} pieces  leaked tasks {leaked}  {outcome}"


async def show_backpressure(buffer: int, reader_ms: float) -> None:
    """Measured, not simulated: a slow reader against a fast sender."""
    async with scripted_server() as (url, log), httpx.AsyncClient(base_url=url) as http:
        client = ModelClient(http, Limits(buffer=buffer))
        started = time.perf_counter()
        async with client.stream("/bulky") as stream:
            read = 0
            async for _ in stream:
                await asyncio.sleep(reader_ms / 1000)
                read += 1
                if read == 40:
                    break
            sent, total = log.events_sent, SCENARIOS["bulky"].tokens
        seconds = time.perf_counter() - started
    print(f"Reader took 40 of {total} pieces in {seconds:.2f} s (measured on this machine)")
    print(f"Most pieces held by the client: {stream.peak_buffered} (limit {buffer})")
    print(f"Pieces the server had managed to send: {sent} of {total}")


async def demo_streams() -> None:
    limits = Limits(first_token_seconds=0.2, idle_seconds=0.2)
    for name in ("complete", "silent", "stalls", "drops", "garbage", "fails", "overloaded"):
        print("  " + await run_scenario(name, limits))
    print("  " + await run_scenario("endless", Limits(), stop_after=4))


def demo() -> None:
    print("1. Tokens: byte-pair tokenizer, 300 merges learned from 22 support paragraphs\n")
    show_tokens(300, None)
    print("\n2. The KV cache: a tiny random-weight transformer run both ways\n")
    show_cache(64, 16)
    print("\n3. Sampling: hand-written scores for the word after 'Your parcel is'\n")
    show_sampling([(0, 1), (0.5, 1), (1, 1), (1, 0.8), (2, 1)])
    print("\n4. Cost and waiting: simulated clock, example speeds and prices, 150 output tokens")
    print("   The last three columns reuse the prompt prefix from the previous request.\n")
    show_costs(150, 10)
    print("\n5. Streaming: real loopback sockets, scripted replies\n")
    asyncio.run(demo_streams())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w02_token_lab", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run all five parts")
    tokens = commands.add_parser("tokens", help="train the tokenizer and split text")
    tokens.add_argument("--merges", type=int, default=300)
    tokens.add_argument("--text")
    cache = commands.add_parser("cache", help="count arithmetic with and without a KV cache")
    cache.add_argument("--prompt", type=int, default=64)
    cache.add_argument("--new", type=int, default=16)
    sample = commands.add_parser("sample", help="try temperature and top-p")
    sample.add_argument("--temperature", type=float, default=1.0)
    sample.add_argument("--top-p", type=float, default=1.0)
    sample.add_argument("--draws", type=int, default=1000)
    sample.add_argument("--seed", type=int, default=3)
    cost = commands.add_parser("cost", help="compare two model profiles on a simulated clock")
    cost.add_argument("--output", type=int, default=150)
    cost.add_argument("--turns", type=int, default=10)
    pressure = commands.add_parser("backpressure", help="measure a slow reader for real")
    pressure.add_argument("--buffer", type=int, default=8)
    pressure.add_argument("--reader-ms", type=float, default=5)
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                demo()
            case "tokens":
                show_tokens(args.merges, args.text)
            case "cache":
                show_cache(args.prompt, args.new)
            case "sample":
                show_sampling([(args.temperature, args.top_p)], args.draws, args.seed)
            case "cost":
                show_costs(args.output, args.turns)
            case _:
                asyncio.run(show_backpressure(args.buffer, args.reader_ms))
    except ValueError as exc:
        print(f"Cannot run this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
