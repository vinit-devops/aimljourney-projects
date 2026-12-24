"""Command line entry point. Run `uv run python -m w08_rag_eval --help`."""

import argparse
import sys
from collections import Counter
from dataclasses import replace

from .dataset import (
    Dataset,
    apply_corrections,
    load_corrections,
    load_dataset,
    load_passages,
)
from .experiment import Config, Lab, Result, changed_cases, compare, diagnose, summarize
from .grader import THRESHOLD, load_claims, supported
from .metrics import agreement


def show_dataset(d: Dataset) -> None:
    kinds = Counter(c.kind for c in d.cases)
    print(f"Dataset v{d.version} ({d.digest}, parent {d.parent or 'none'})")
    print("  " + ", ".join(f"{n} {k}" for k, n in kinds.items()), end="; ")
    print(f"{len(d.select('dev'))} dev, {len(d.select('test'))} test")


def show_comparison(runs: list[tuple[Config, list[Result]]], k: int) -> None:
    print(f"{'Test split':34}" + "".join(f"{c.name:>14}" for c, _ in runs))
    print(f"{'  settings chosen on dev':34}", end="")
    print("".join(f"{f'g{c.graph_weight} r{c.refuse_below}':>14}" for c, _ in runs))
    summaries = [summarize(results, k) for _, results in runs]
    rows = {
        f"  recall@{k}": "recall",
        f"  every needed passage in top {k}": "all_found",
        "  mean reciprocal rank": "mrr",
        f"  nDCG@{k}": "ndcg",
        "  answer correct": "correct",
        "  claims graded as grounded": "faithful",
        "  answered an unanswerable one": "answered_unanswerable",
    }
    for label, field in rows.items():
        values = [getattr(s, field) for s in summaries]
        print(f"{label:34}" + "".join(f"{'-' if v is None else f'{v:.2f}':>14}" for v in values))
    for kind in ("single", "multi_hop"):
        parts = [summarize([r for r in rs if r.case.kind == kind], k) for _, rs in runs]
        print(f"  {kind + ' answers correct':32}" + "".join(f"{p.correct:>14.2f}" for p in parts))
    gained, lost = changed_cases(runs[0][1], runs[1][1])
    print(f"  graph fixed {len(gained)}: {' '.join(gained) or '-'}")
    print(f"  graph broke {len(lost)}: {' '.join(lost) or '-'}")


def show_failures(runs: list[tuple[Config, list[Result]]], k: int) -> None:
    print("Why answers were wrong")
    for config, results in runs:
        reasons = Counter(diagnose(r, k) for r in results if not r.correct)
        for reason, count in sorted(reasons.items()):
            print(f"  {config.name:14}{count:3}  {reason}")


def show_grader(threshold: float) -> None:
    claims, passages = load_claims(), load_passages()
    verdicts = [supported(c.claim, [passages[e] for e in c.evidence], threshold) for c in claims]
    a = agreement([c.human for c in claims], verdicts)
    print(f"Grader against {a.total} human labels, threshold {threshold}")
    print(f"  agrees {a.accuracy:.2f}, kappa {a.kappa:.2f}", end="")
    print(f", unsupported claims it accepted {a.missed_unsupported:.2f}")
    for trap in dict.fromkeys(c.trap for c in claims):
        group = [(c, v) for c, v in zip(claims, verdicts, strict=True) if c.trap == trap]
        wrong = [c for c, v in group if c.human != v]
        example = f'  e.g. "{wrong[0].claim}"' if wrong else ""
        print(f"  {trap:14}{len(wrong)} of {len(group)} wrong{example}")


def demo() -> None:
    lab, v1, k = Lab(load_passages()), load_dataset(), 4
    show_dataset(v1)
    print()
    runs = compare(lab, v1, k, "copy")
    show_comparison(runs, k)
    print()
    show_failures(runs, k)
    print("\nSame retrieval, but the writer changes some numbers")
    for config, _ in runs:
        s = summarize(lab.run(replace(config, writer="careless"), v1.select("test")), k)
        print(
            f"  {config.name:14} answer correct {s.correct:.2f}, claims grounded {s.faithful:.2f}"
        )
    print()
    show_grader(THRESHOLD)
    print()
    v2 = apply_corrections(v1, load_corrections())
    show_dataset(v2)
    print("  Same system, same settings, scored on both versions (test split):")
    for config, results in runs:
        after = lab.run(config, v2.select("test"))
        old, new = summarize(results, k), summarize(after, k)
        print(f"  {config.name:14} answer correct {old.correct:.3f} on v1, {new.correct:.3f} on v2")


def explain(case_id: str) -> int:
    lab, k = Lab(load_passages()), 4
    case = next((c for c in load_dataset().cases if c.id == case_id), None)
    if case is None:
        print(f"no case called {case_id}", file=sys.stderr)
        return 2
    print(f"{case.id} [{case.split}, {case.kind}] {case.question}")
    print(f"  expected: {case.answer}, from {', '.join(case.evidence) or 'nowhere'}")
    for config in (Config("vector"), Config("vector+graph", graph_weight=0.4)):
        result = lab.run(config, [case])[0]
        print(f"  {config.name}: {diagnose(result, k)}")
        for passage_id, claim in zip(result.ranked, result.claims, strict=False):
            print(f"    {'*' if passage_id in case.evidence else ' '} {passage_id:18}{claim}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w08_rag_eval", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="compare, diagnose, check the grader, apply corrections")
    run = commands.add_parser("compare", help="compare both configurations on the test split")
    run.add_argument("--k", type=int, default=4, choices=range(1, 11), metavar="1..10")
    run.add_argument("--writer", choices=["copy", "careless"], default="copy")
    grade = commands.add_parser("grade", help="check the grader against human labels")
    grade.add_argument("--threshold", type=float, default=THRESHOLD)
    one = commands.add_parser("explain", help="show one case under both configurations")
    one.add_argument("case")
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
    elif args.command == "compare":
        runs = compare(Lab(load_passages()), load_dataset(), args.k, args.writer)
        show_comparison(runs, args.k)
        show_failures(runs, args.k)
    elif args.command == "grade":
        show_grader(args.threshold)
    else:
        return explain(args.case)
    return 0


if __name__ == "__main__":
    sys.exit(main())
