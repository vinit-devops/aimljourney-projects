"""Command line entry point. Run `uv run python -m w06_hybrid_search --help`."""

import argparse
import sys
import time

import numpy as np

from .corpus import load_queries, make_chunks, training_queries
from .engine import METHODS, Engine
from .evaluate import Scores, compare, evaluate
from .packing import pack
from .pipeline import EmbeddingService, embed_all, run_simulated

KINDS = ("code", "words", "paraphrase")


def build(contextual: bool = True) -> Engine:
    engine = Engine(make_chunks(), contextual)
    engine.train_reranker(training_queries())
    return engine


def score_all(engine: Engine) -> dict[str, Scores]:
    return {m: evaluate(engine, load_queries(), m) for m in METHODS}


def show_scores(results: dict[str, Scores], label: str) -> None:
    queries = load_queries()
    for method, scores in results.items():
        parts = [
            Scores([r for r, q in zip(scores.ranks, queries, strict=True) if q.kind == kind]).mrr
            for kind in KINDS
        ]
        print(
            f"  {label:14}{method:8}{scores.recall_at_5:>9.0%}{scores.mrr:>7.2f}"
            + "".join(f"{p:>12.2f}" for p in parts)
        )


def show_comparison(results: dict[str, Scores], before: str, after: str) -> None:
    c = compare(results[before], results[after])
    print(
        f"  {before + ' to ' + after:18}better {c.better:>2}  worse {c.worse:>2}  same {c.same:>2}"
        f"  MRR {c.difference:+.2f}  p = {c.p_value:.3f}"
    )


def show_changes(results: dict[str, Scores], before: str, after: str, only_worse: bool) -> None:
    for q, a, b in zip(load_queries(), results[before].ranks, results[after].ranks, strict=True):
        if a == b or (only_worse and (b or 99) < (a or 99)):
            continue
        print(f"  {q.kind:11}{a or 'miss':>4} to {b or 'miss':<5}{q.text}")


def show_packing(engine: Engine, budgets: list[int]) -> None:
    queries = load_queries()
    print(f"  {'budget':>8}{'chunks used':>13}{'tokens used':>13}{'right chunk inside':>20}")
    for budget in budgets:
        packs = [
            pack([engine.chunks[i] for i in engine.search(q.text, "rerank", 10)], budget)
            for q in queries
        ]
        inside = [
            q.relevant in {c.id for c in p.chunks} for q, p in zip(queries, packs, strict=True)
        ]
        used = float(np.mean([len(p.chunks) for p in packs]))
        tokens = float(np.mean([p.tokens for p in packs]))
        print(f"  {budget:>8}{used:>13.1f}{tokens:>13.0f}{np.mean(inside):>20.0%}")


def show_pipeline(engine: Engine, parallel: int, per_second: float) -> None:
    print(f"  {'client setting':34}{'accepted':>9}{'refused':>9}{'seconds':>9}  result")
    settings = {
        "no limits": (100, 1000.0),
        "3 at once, no pacing": (3, 1000.0),
        f"{parallel} at once, {per_second:g} a second": (parallel, per_second),
    }
    for name, (slots, rate) in settings.items():
        service = EmbeddingService(engine.embedder.embed)
        try:
            vectors, seconds = run_simulated(
                embed_all(engine.texts, service, parallel=slots, per_second=rate)
            )
            result, spent = f"{len(vectors)} vectors in order", f"{seconds:.1f}"
        except RuntimeError as exc:
            result, spent = f"failed: {exc}", "-"
        print(f"  {name:34}{service.accepted:>9}{service.refused:>9}{spent:>9}  {result}")


def demo() -> None:
    chunks, queries = make_chunks(), load_queries()
    print(f"{len(chunks)} chunks, {len(queries)} labelled queries. Small learned vectors, no LLM\n")
    with_context, without = build(), build(contextual=False)
    results = score_all(with_context)
    print("1. Scores (the last three columns are MRR by kind of query)")
    print(
        f"  {'chunks':14}{'method':8}{'recall@5':>9}{'MRR':>7}" + "".join(f"{k:>12}" for k in KINDS)
    )
    show_scores(score_all(without), "bare")
    show_scores(results, "with context")
    print("\n2. The same queries before and after each change, with context")
    pairs = (("bm25", "hybrid"), ("dense", "hybrid"), ("hybrid", "rerank"), ("dense", "rerank"))
    for before, after in pairs:
        show_comparison(results, before, after)
    print("\n3. Queries where hybrid ranks the right chunk lower than BM25 alone")
    show_changes(results, "bm25", "hybrid", only_worse=True)
    print("\n4. Still not in the top 5 after reranking")
    for q, rank in zip(queries, results["rerank"].ranks, strict=True):
        if rank is None or rank > 5:
            print(f"  {q.kind:11}{rank or 'miss':>4}  {q.text}")
    print("\n5. Packing the reranked chunks into a token budget")
    show_packing(with_context, [60, 120, 240])
    print("\n6. Embedding 18 batches: service allows 3 at once and 5 a second (simulated clock)")
    show_pipeline(with_context, 3, 5)


def show_search(text: str, method: str, bare: bool) -> None:
    engine = build(contextual=not bare)
    for i in engine.search(text, method, 5):
        print(f"{engine.chunks[i].id:34}{engine.chunks[i].text}")


def show_timing(repeats: int) -> None:
    """Measured on this machine, in memory, one query at a time."""
    engine = build()
    print(f"{'method':8}{'median':>10}{'p95':>10}   {repeats * len(load_queries())} searches each")
    for method in METHODS:
        spent: list[float] = []
        for _ in range(repeats):
            for q in load_queries():
                started = time.perf_counter()
                engine.search(q.text, method, 10)
                spent.append(1000 * (time.perf_counter() - started))
        median, p95 = np.percentile(spent, [50, 95])
        print(f"{method:8}{median:>7.2f} ms{p95:>7.2f} ms")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w06_hybrid_search", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the whole benchmark")
    search = commands.add_parser("search", help="run one query")
    search.add_argument("text")
    search.add_argument("--method", choices=METHODS, default="rerank")
    search.add_argument("--bare", action="store_true", help="index chunks without context")
    diff = commands.add_parser("compare", help="show every query whose rank changed")
    diff.add_argument("before", choices=METHODS)
    diff.add_argument("after", choices=METHODS)
    diff.add_argument("--k", type=int, default=60, help="the constant in rank fusion")
    timing = commands.add_parser("timing", help="measure real search times")
    timing.add_argument("--repeats", type=int, default=20)
    pipeline = commands.add_parser("pipeline", help="try other client limits")
    pipeline.add_argument("--parallel", type=int, default=3)
    pipeline.add_argument("--per-second", type=float, default=5)
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                demo()
            case "search":
                show_search(args.text, args.method, args.bare)
            case "compare":
                engine = build()
                engine.k = args.k
                results = score_all(engine)
                show_comparison(results, args.before, args.after)
                show_changes(results, args.before, args.after, only_worse=False)
            case "timing":
                show_timing(args.repeats)
            case _:
                show_pipeline(build(), args.parallel, args.per_second)
    except ValueError as exc:
        print(f"Cannot run this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
