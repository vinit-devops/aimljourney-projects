"""Command line entry point. Run `uv run python -m w08_doc_extraction --help`."""

import argparse
import sys
from pathlib import Path

from .experiment import bad_files, noise_sweep, try_file
from .fields import answer, correct, extract, load_rules, verify
from .pdf import PdfError
from .sample import Damage, sample_pdf

QUESTIONS = [
    "When was the order delivered?",
    "What is the net weight on the ticket?",
    "What is the seal number?",
    "Who drove the truck?",
]


def show_fields(data: bytes, threshold: float) -> None:
    print(f"  {'field':20}{'value':16}{'how':6}{'sure':>5}  where")
    for f in extract(data, load_rules(), threshold).values():
        where = f"p{f.citation.page} [{f.citation.box}]" if f.citation else "-"
        flag = f"  REVIEW: {'; '.join(f.problems)}" if f.needs_review else ""
        print(f"  {f.name:20}{f.value or '-':16}{f.method:6}{f.confidence:5.2f}  {where}{flag}")


def show_noise(levels: list[float], threshold: float, scans: int) -> None:
    print(f"  {'noise':>6}{'char errors':>13}{'accepted':>10}{'accepted wrong':>16}", end="")
    print(f"{'caught later':>14}")
    for r in noise_sweep(load_rules(), levels, threshold, scans):
        print(f"  {r.noise:6.2f}{r.character_errors:13.1%}{r.accepted:10.0%}", end="")
        print(f"{r.accepted_wrong:>9} of {r.fields:<4}{r.caught_by_shape_or_sums:>14}")


def show_bad_files() -> bool:
    refused = True
    for name, data in bad_files():
        reason = try_file(data)
        refused &= reason != "accepted"
        print(f"  {name:42}{reason}")
    return refused


def demo() -> int:
    data, rules = sample_pdf(), load_rules()
    print(f"1. Fields from a {len(data)}-byte PDF: two typed pages and one scan with a scratch")
    show_fields(data, 0.6)
    fields = extract(data, rules)
    print("\n2. Questions")
    for question in QUESTIONS:
        print(f"  {question}\n    {answer(question, fields, rules)}")
    print("\n3. A person looks at the cited box and settles the seal number")
    fields["seal_number"] = correct(fields["seal_number"], "80B316", "reviewer-a")
    seal = fields["seal_number"]
    print(f"    {answer('What is the seal number?', fields, rules)}")
    print(
        f"    the machine had read {seal.machine_value}; box still checks out: {verify(data, seal)}"
    )
    print("\n4. Simulated noise on the scan, 20 copies at each level")
    for threshold in (0.6, 0.0):
        print(f"  Accept a field when confidence is at least {threshold}")
        show_noise([0.1, 0.2, 0.3], threshold, 20)
    print("\n5. Files that must be refused")
    return 0 if show_bad_files() else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w08_doc_extraction", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="extract, answer, review, add noise and refuse bad files")
    make = commands.add_parser("make", help="write the sample PDF so you can open it")
    make.add_argument("--out", type=Path, default=Path(".runs/sample.pdf"))
    make.add_argument("--noise", type=float, default=0.0)
    read = commands.add_parser("read", help="extract the fields from a PDF in this format")
    read.add_argument("file", type=Path)
    read.add_argument("--threshold", type=float, default=0.6)
    noise = commands.add_parser("noise", help="sweep noise levels at one threshold")
    noise.add_argument("--levels", default="0.1,0.2,0.3")
    noise.add_argument("--threshold", type=float, default=0.6)
    noise.add_argument("--scans", type=int, default=20)
    args = parser.parse_args(argv)
    if args.command == "demo":
        return demo()
    if args.command == "make":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(sample_pdf(Damage(noise=args.noise)))
        print(f"wrote {args.out}")
    elif args.command == "read":
        try:
            show_fields(args.file.read_bytes(), args.threshold)
        except (OSError, PdfError) as exc:
            print(f"Refused: {exc}", file=sys.stderr)
            return 1
    else:
        show_noise([float(v) for v in args.levels.split(",")], args.threshold, args.scans)
    return 0


if __name__ == "__main__":
    sys.exit(main())
