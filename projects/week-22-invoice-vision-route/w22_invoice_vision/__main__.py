"""Command line entry point. Run `uv run python -m w22_invoice_vision --help`."""

import argparse
import json
import sys

from .contracts import FIELDS
from .evaluate import Bench, Score, noise_sweep
from .layout import phrases, regions
from .plugin import InvoicePlugin, PluginError, Registry
from .router import Policy
from .vision import read_grid

POLICIES: tuple[Policy, ...] = ("text", "vision", "both", "routed")


def print_policies(scores: list[Score]) -> None:
    print(f"{'Policy':10}{'Fields right':>14}{'Reviewed':>10}{'Wrong, accepted':>17}", end="")
    print(f"{'Model $/doc':>13}{'With review $/doc':>19}")
    for s in scores:
        print(
            f"{s.policy:10}{s.field_accuracy:>14.0%}{s.reviews:>10}{len(s.wrong_accepted):>17}"
            f"{s.model_cost:>13.5f}{s.cost_with_review:>19.3f}"
        )


def demo() -> None:
    bench = Bench()
    scores = [bench.score(policy) for policy in POLICIES]
    routed = scores[-1]
    print(f"{len(bench.cases)} synthetic invoices. A small font matcher stands in for a vision")
    print("model. Prices are example numbers.\n")
    print(f"{'Document':20}{'Route':8}{'Fields':>7}  Result")
    for o in routed.outcomes:
        verdict = "review: " + o.extraction.problems[0] if o.extraction.needs_review else "accepted"
        verdict += "  <- WRONG" if o.wrong_and_accepted else ""
        marks = f"{sum(o.correct.values())}/{len(o.correct)}"
        print(f"{o.case.id:20}{o.extraction.route:8}{marks:>7}  {verdict}")
    print()
    print_policies(scores)
    print("\nAccuracy by field     " + "".join(f"{s.policy:>9}" for s in scores))
    for name in (*FIELDS, "lines"):
        print(f"  {name:20}" + "".join(f"{s.accuracy_of(name):>9.0%}" for s in scores))
    print("\nWrong but accepted, by policy")
    for s in scores:
        print(f"  {s.policy:8}{', '.join(s.wrong_accepted) or 'none'}")


def inspect(document_id: str) -> int:
    bench = Bench()
    if document_id not in bench.documents:
        print(f"Unknown document. Choose from: {', '.join(bench.documents)}", file=sys.stderr)
        return 2
    grid = read_grid(bench.documents[document_id].pixels)
    print(f"{document_id}: straightened by {-grid.skew_degrees:.2f} degrees\n")
    for region in regions(phrases(grid)):
        b = region.box
        print(f"[{region.kind}] rows {b.top}-{b.bottom - 1}, columns {b.left}-{b.right - 1}")
        for row in range(b.top, b.bottom):
            print("   " + grid.rows[row].rstrip())
    print("\n--- embedded text, in stored order ---")
    print(bench.documents[document_id].text_layer or "(none)")
    return 0


def shares(value: str) -> list[float]:
    levels = [float(part) for part in value.split(",")]
    if any(not 0 <= level <= 0.5 for level in levels):
        raise argparse.ArgumentTypeError("noise levels must lie between 0 and 0.5")
    return levels


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w22_invoice_vision", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="evaluate four routing policies on every document")
    look = commands.add_parser("inspect", help="show the regions and text read from one document")
    look.add_argument("document_id")
    threshold = commands.add_parser("threshold", help="vary the amount that triggers a pixel check")
    threshold.add_argument("--verify-above", type=int, nargs="+", default=[0, 100, 500, 100000])
    noise = commands.add_parser("noise", help="add noise until reading fails")
    noise.add_argument("--levels", type=shares, default=shares("0,0.1,0.2,0.3,0.35,0.4"))
    call = commands.add_parser("call", help="call the typed plugin as an agent would")
    call.add_argument("arguments", help='JSON, for example {"document_id": "clean-1"}')
    args = parser.parse_args(argv)

    if args.command == "demo":
        demo()
    elif args.command == "inspect":
        return inspect(args.document_id)
    elif args.command == "threshold":
        bench = Bench()
        print(f"{'Verify above':>13}{'Image reads':>13}{'Reviewed':>10}{'Model $/doc':>13}  Wrong")
        for amount in args.verify_above:
            s = bench.score("routed", amount * 100)
            looked = sum(o.extraction.route != "text" for o in s.outcomes)
            wrong = ", ".join(s.wrong_accepted) or "none"
            print(f"{amount:>13}{looked:>13}{s.reviews:>10}{s.model_cost:>13.5f}  {wrong}")
    elif args.command == "noise":
        print(f"{'Noise':>6}{'Fields right':>14}{'Reviewed':>10}{'Wrong, accepted':>17}   (of 6)")
        for level, accuracy, reviewed, wrong in noise_sweep(args.levels):
            print(f"{level:>6.0%}{accuracy:>14.0%}{reviewed:>10}{wrong:>17}")
    else:
        registry = Registry([InvoicePlugin(Bench().documents)])
        try:
            answer = registry.call("invoice.extract", json.loads(args.arguments))
        except (PluginError, json.JSONDecodeError) as exc:
            print(exc, file=sys.stderr)
            return 2
        print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
