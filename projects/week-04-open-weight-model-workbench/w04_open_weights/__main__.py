"""Command line entry point. Run `uv run python -m w04_open_weights --help`."""

import argparse
import cProfile
import pstats
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import checkpoint as ck
from .data import Dataset, expand_jargon, make_messages, unseen
from .facts import compare_facts
from .model import (
    Weights,
    accuracy,
    adapted_logits,
    logits,
    merge,
    new_weights,
    train,
    train_adapter,
)
from .quantize import as_tensors, quantize_all, restore_all, weight_gigabytes

PLAIN_TRAIN, JARGON_TRAIN = make_messages("plain", 600, 1), make_messages("jargon", 180, 1)
PLAIN_TEST = unseen(make_messages("plain", 600, 2), PLAIN_TRAIN)
JARGON_TEST = unseen(make_messages("jargon", 600, 2), JARGON_TRAIN)


def train_base() -> Weights:
    return train(new_weights(), PLAIN_TRAIN)


def file_size(tensors: dict[str, np.ndarray]) -> int:
    with tempfile.TemporaryDirectory() as folder:
        return ck.save_tensors(Path(folder) / "model.safetensors", tensors)


def show_quantization(base: Weights, bit_widths: list[int], block: int = 32) -> None:
    reference = logits(base, PLAIN_TEST.inputs).argmax(1)
    full = file_size(base)
    print(f"{'Weights':10}{'file bytes':>11}{'size':>7}{'mean error':>12}{'correct':>9}", end="")
    print(f"{'same answer':>13}{'8B model':>10}")
    print(f"{'float32':10}{full:>11,}{1:>7.0%}{0:>12.4f}{accuracy(base, PLAIN_TEST):>9.1%}", end="")
    print(f"{1:>13.1%}{weight_gigabytes(8e9, 32):>7.1f} GB")
    for bits in bit_widths:
        layers = quantize_all(base, bits, block)
        small = restore_all(layers)
        size = file_size(as_tensors(layers))
        error = float(np.mean([np.abs(small[n] - base[n]).mean() for n in base]))
        same = float((logits(small, PLAIN_TEST.inputs).argmax(1) == reference).mean())
        # Each block also stores one 32-bit scale, which adds 32 / block bits to every weight.
        memory = weight_gigabytes(8e9, bits + 32 / block)
        print(
            f"{f'int{bits}':10}{size:>11,}{size / full:>7.0%}{error:>12.4f}"
            f"{accuracy(small, PLAIN_TEST):>9.1%}{same:>13.1%}{memory:>7.1f} GB"
        )


def show_adaptation(base: Weights, ranks: list[int]) -> None:
    """Every option starts from the same base and sees the same 180 jargon messages."""
    print(f"{'Option':22}{'numbers trained':>16}{'file bytes':>12}{'jargon':>9}{'plain':>8}")

    def row(name: str, trained: int, size: int, jargon: float, plain: float) -> None:
        print(f"{name:22}{trained:>16,}{size:>12,}{jargon:>9.1%}{plain:>8.1%}")

    row("base, unchanged", 0, 0, accuracy(base, JARGON_TEST), accuracy(base, PLAIN_TEST))
    looked_up = [
        accuracy(base, Dataset(expand_jargon(d.texts), d.labels)) for d in (JARGON_TEST, PLAIN_TEST)
    ]
    row("base with glossary", 0, 0, *looked_up)
    for rank in ranks:
        adapter = train_adapter(base, JARGON_TRAIN, rank)
        merged = merge(base, adapter)
        scores = accuracy(merged, JARGON_TEST), accuracy(merged, PLAIN_TEST)
        row(f"LoRA rank {rank}", adapter.parameters, file_size(adapter.parts), *scores)
    full = train(base, JARGON_TRAIN)
    count = sum(w.size for w in full.values())
    row(
        "full fine-tune", count, file_size(full),
        accuracy(full, JARGON_TEST), accuracy(full, PLAIN_TEST),
    )  # fmt: skip


def show_merge(base: Weights) -> None:
    before = {k: v.copy() for k, v in base.items()}
    adapter = train_adapter(base, JARGON_TRAIN, 4)
    side_by_side = adapted_logits(base, adapter, JARGON_TEST.inputs)
    gap = np.abs(side_by_side - logits(merge(base, adapter), JARGON_TEST.inputs)).max()
    frozen = all(np.array_equal(before[k], base[k]) for k in base)
    print(f"Base weights unchanged by adapter training: {'yes' if frozen else 'NO'}")
    print(f"Merged and side-by-side scores equal to within 1e-9: {'yes' if gap < 1e-9 else 'NO'}")


def show_tampering(base: Weights) -> None:
    source = ck.Source("ticket-sorter-base", "CC0-1.0", "none", "60 Adam steps, seed 0")

    def attempt(name: str, folder: Path, approved: str) -> None:
        try:
            ck.verify(folder, approved)
            tensors = ck.load_tensors(folder / "model.safetensors")
            print(f"  {name:38}loaded {len(tensors)} tensors")
        except ck.CheckpointError as exc:
            print(f"  {name:38}REFUSED {exc}")

    with tempfile.TemporaryDirectory() as root:
        folder = Path(root)
        model = folder / "model.safetensors"
        ck.save_tensors(model, base)
        approved = ck.write_manifest(folder, source)
        original = model.read_bytes()
        attempt("untouched", folder, approved)
        model.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        attempt("one bit flipped in the weights", folder, approved)
        ck.write_manifest(folder, source)
        attempt("weights and manifest both replaced", folder, approved)
        model.write_bytes(original)
        ck.write_manifest(folder, source)
        # An empty pickle. A hostile one could name any function to call during loading.
        (folder / "optimizer.pkl").write_bytes(b"\x80\x04N.")
        attempt("a pickle file added", folder, approved)
        (folder / "optimizer.pkl").unlink()
        attempt("restored", folder, approved)


def show_facts(changes: int) -> None:
    print(f"{'':20}{'':20}{'correct':>8}{'wrong':>7}{'no answer':>11}")
    for when, rows in compare_facts(changes).items():
        for name, s in rows.items():
            print(f"{when:20}{name:20}{s.correct:>8}{s.wrong:>7}{s.no_answer:>11}")


def show_profile(lines: int) -> None:
    """Real timings from this machine. Profile before you optimize."""
    profiler = cProfile.Profile()
    profiler.enable()
    base = train_base()
    for text in PLAIN_TEST.texts:
        logits(base, Dataset([text], np.array([0])).inputs)
    profiler.disable()
    pstats.Stats(profiler).strip_dirs().sort_stats("cumulative").print_stats(lines)


def demo() -> None:
    base = train_base()
    tests = f"{len(PLAIN_TEST.texts)} plain and {len(JARGON_TEST.texts)} jargon"
    print(f"Base model: 6 message types, trained on 600 plain messages. Tests: {tests}\n")
    print("1. Quantization: fewer bits for each weight (last column is arithmetic, not a test)\n")
    show_quantization(base, [8, 4, 3, 2])
    print("\n2. Adapting to depot jargon with 180 examples\n")
    show_adaptation(base, [1, 4])
    show_merge(base)
    print("\n3. Checkpoint provenance\n")
    show_tampering(base)
    print("\n4. Facts that change: 24 depot closing times, then 8 change and one depot opens\n")
    show_facts(8)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w04_open_weights", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run all four parts")
    quantize = commands.add_parser("quantize", help="try one bit width and block size")
    quantize.add_argument("--bits", type=int, default=4)
    quantize.add_argument("--block", type=int, default=32)
    lora = commands.add_parser("lora", help="train adapters of several ranks")
    lora.add_argument("--ranks", default="1,2,4,6")
    facts = commands.add_parser("facts", help="change some facts and ask again")
    facts.add_argument("--changes", type=int, default=8)
    commands.add_parser("verify", help="tamper with a checkpoint and try to load it")
    profile = commands.add_parser("profile", help="measure where the time goes")
    profile.add_argument("--lines", type=int, default=12)
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                demo()
            case "quantize":
                show_quantization(train_base(), [args.bits], args.block)
            case "lora":
                show_adaptation(train_base(), [int(r) for r in args.ranks.split(",")])
            case "facts":
                show_facts(args.changes)
            case "verify":
                show_tampering(train_base())
            case _:
                show_profile(args.lines)
    except ValueError as exc:
        print(f"Cannot run this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
