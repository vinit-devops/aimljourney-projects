"""Command line entry point. Run `uv run python -m w35_ranking --help`."""

import argparse
import sys

import numpy as np

from .data import build, viewing_histories
from .experiments import Result, candidate_recall, click_training, compare, gain, leakage
from .index import sweep
from .recommend import compare_recommenders
from .retrieve import Catalogue


def table(rows: list[Result]) -> None:
    print(f"  {'':34}{'Recall@10':>10}{'NDCG@10':>10}")
    for row in rows:
        print(f"  {row.name:34}{np.mean(row.recall):>10.2f}{np.mean(row.ndcg):>10.2f}")


def print_search(seed: int, split: str) -> None:
    data = build(seed)
    catalogue = Catalogue(data.items)
    queries = data.test if split == "test" else data.validation
    print(f"Search: {len(data.items)} items, trained on {len(data.train)} queries, ", end="")
    print(f"measured on {len(queries)} {split} queries")
    rows = compare(data, catalogue, queries)
    table(rows)
    mean, low, high = gain(rows[0], rows[-1])
    print(f"  Learned ranker against baseline: {mean:+.2f} recall, 95% [{low:+.2f}, {high:+.2f}]")
    print(f"  Relevant items among the candidates: {candidate_recall(catalogue, queries):.2f}")
    better = np.array(rows[-1].recall) - np.array(rows[0].recall)
    print(f"  Queries better {int((better > 0).sum())}, same {int((better == 0).sum())}, ", end="")
    print(f"worse {int((better < 0).sum())}")


def print_leakage(seed: int) -> None:
    data = build(seed)
    print("A feature that counts past clicks for the same query")
    table(leakage(data, Catalogue(data.items)))


def print_clicks(seed: int, steepness: float) -> None:
    data = build(seed)
    print(f"Training on simulated clicks, chance of looking at place p is 1/p^{steepness:g}")
    table(click_training(data, Catalogue(data.items), steepness))


def print_index(count: int, clusters: int, probes: list[int]) -> None:
    print(f"IVF index: {count} vectors, {clusters} clusters")
    print(f"  {'probes':>6}{'recall of true top 10':>24}{'vectors compared':>19}")
    for row in sweep(count, clusters, probes):
        share = row.compared / count
        print(f"  {row.probes:>6}{row.recall:>24.2f}{row.compared:>12.0f} {share:>5.0%}")


def print_recommend(balance: float) -> None:
    data = build()
    vectors = Catalogue(data.items).vectors
    print("Recommendations: predict the last view of 600 invented people")
    print(f"  {'':34}{'Recall@10':>10}{'topics':>10}")
    for row in compare_recommenders(viewing_histories(data.items), data.items, vectors, balance):
        print(f"  {row.name:34}{row.recall:>10.2f}{row.topics:>10.1f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w35_ranking", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run every comparison once")
    search = commands.add_parser("search", help="compare search systems")
    search.add_argument("--seed", type=int, default=35)
    search.add_argument("--split", choices=["validation", "test"], default="validation")
    clicks = commands.add_parser("clicks", help="train on biased clicks")
    clicks.add_argument("--steepness", type=float, default=1.0)
    index = commands.add_parser("index", help="trade recall for work in a vector index")
    index.add_argument("--items", type=int, default=10000)
    index.add_argument("--clusters", type=int, default=100)
    index.add_argument("--probes", default="1,2,5,10,25,100")
    recommend = commands.add_parser("recommend", help="predict the next view")
    recommend.add_argument("--balance", type=float, default=0.5)
    args = parser.parse_args(argv)

    if args.command == "demo":
        print("All items, labels and clicks are invented. The algorithms and scores are real.\n")
        print_search(35, "test")
        print()
        print_leakage(35)
        print()
        print_clicks(35, 1.0)
        print()
        print_index(10000, 100, [1, 2, 5, 10, 25, 100])
        print()
        print_recommend(0.5)
    elif args.command == "search":
        print_search(args.seed, args.split)
    elif args.command == "clicks":
        if args.steepness < 0:
            print("steepness can't be negative", file=sys.stderr)
            return 2
        print_clicks(35, args.steepness)
    elif args.command == "recommend":
        if not 0 <= args.balance <= 1:
            print("balance must be between 0 and 1", file=sys.stderr)
            return 2
        print_recommend(args.balance)
    else:
        probes = [int(p) for p in args.probes.split(",")]
        if not 1 <= args.clusters <= args.items or not all(1 <= p <= args.clusters for p in probes):
            print("need 1 <= probes <= clusters <= items", file=sys.stderr)
            return 2
        print_index(args.items, args.clusters, probes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
