"""Command line entry point. Run `uv run python -m w36_content_pipeline --help`."""

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from .crdt import Edit, Replica, by_position
from .evaluate import Modality, sweep
from .media import draw, play
from .pipeline import Conflict, Pipeline
from .storage import FolderBlobs

NOTES = Path(__file__).parent.parent / "fixtures/notes.json"


def print_errors(modality: Modality, levels: list[float], copies: int) -> None:
    texts = json.loads(NOTES.read_text())[modality]
    print(f"{modality}: {len(texts)} notes, {copies} noisy copies each")
    print(f"  {'noise':>5}{'characters wrong':>19}{'words wrong':>13}", end="")
    print(f"{'numbers wrong':>15}{'confidence':>12}")
    for row in sweep(texts, modality, levels, copies):
        e = row.errors
        print(f"  {row.noise:>5g}{e.characters:>19.1%}{e.words:>13.1%}", end="")
        print(f"{e.numbers:>15.1%}{row.confidence:>12.2f}")


def print_sync(people: int, edits: int, seed: int) -> None:
    """Everybody types offline, then the edits arrive shuffled and partly twice."""
    rng = random.Random(seed)
    replicas = [Replica(f"r{i}") for i in range(people)]
    start: list[Edit] = [*replicas[0].insert(0, "shared text")]
    sent = list(start)
    for replica in replicas[1:]:
        replica.receive(start)
    for _ in range(edits):
        writer = rng.choice(replicas)
        size = len(writer.text)
        if size and rng.random() < 0.3:
            sent += writer.delete(rng.randrange(size))
        else:
            sent += writer.insert(rng.randint(0, size), rng.choice("abcdefgh"))
    before = len({r.text for r in replicas})
    for replica in replicas:
        delivery = sent + rng.sample(sent, len(sent) // 4)
        rng.shuffle(delivery)
        replica.receive(delivery)
    after = {r.text for r in replicas}
    kept = replicas[0].cells
    print(f"{people} people, {edits} offline edits, delivered shuffled and 25% twice")
    print(f"  different texts before syncing: {before}, after: {len(after)}")
    print(f"  edits still waiting: {sum(len(r.waiting) for r in replicas)}")
    print(f"  characters shown {len(replicas[0].text)}, ", end="")
    print(f"tombstones kept {sum(cell.deleted for cell in kept)}")


def demo() -> None:
    print("1. Two people edit 'PUMP' while offline")
    ana_edit, ben_edit = (0, "OLD "), (4, " LEAKS")
    print(f"  by position, Ana sees: {by_position('PUMP', [ana_edit, ben_edit])}")
    print(f"  by position, Ben sees: {by_position('PUMP', [ben_edit, ana_edit])}")
    ana, ben = Replica("ana"), Replica("ben")
    ben.receive([*ana.insert(0, "PUMP")])
    from_ana, from_ben = ana.insert(*ana_edit), ben.insert(*ben_edit)
    ana.receive([*from_ben])
    ben.receive([*reversed(from_ana)])
    print(f"  with a CRDT: {ana.text} and {ben.text}")

    print("\n2. ", end="")
    print_sync(people=4, edits=200, seed=1)

    print("\n3. How well can the readers read? Everything here is generated, including the noise")
    print_errors("image", [0.1, 0.3, 0.4, 0.5, 0.6], 10)
    print_errors("audio", [0.5, 2, 3, 4, 5], 10)

    print("\n4. Files become searchable, and a deleted document stays gone")
    with tempfile.TemporaryDirectory() as folder:
        now = 0.0
        pipeline = Pipeline(":memory:", FolderBlobs(Path(folder)), lambda: now)
        pipeline.save("shared-note", "text", ana.text.encode())
        pipeline.save("photo", "image", draw("PUMP P-18 LEAKS", 0.3, 1))
        pipeline.save("recording", "audio", play("PUMP P-18 REPAIRED", 2, 1))
        pipeline.save("broken-scan", "image", b"P5\n10 13\n255\ncut off")
        pipeline.drain()
        for hit in pipeline.search("pump"):
            print(
                f"  {hit.document:12} v{hit.version} {hit.text!r}, confidence {hit.confidence:.2f}"
            )
        for document, _, state, attempts, error in pipeline.jobs():
            if state != "done":
                print(f"  {document}: {state} after {attempts} attempts, {error}")
        pipeline.save("photo", "image", draw("PUMP P-18 IS DRY", 0.3, 2), expected=1)
        job = pipeline.claim()
        if job is None:
            raise RuntimeError("the new version should be waiting")
        reading = pipeline.extract(job)  # The worker is slow, and meanwhile the owner deletes.
        pipeline.delete("photo")
        print(f"  late result for the deleted photo accepted: {pipeline.finish(job, reading)}")
        print(f"  'pump' now finds: {[hit.document for hit in pipeline.search('pump')]}")
        try:
            pipeline.save("photo", "image", draw("PUMP", 0, 1))
        except Conflict as exc:
            print(f"  uploading it again: refused, {exc}")
        print(f"  file contents purged: {pipeline.purge()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w36_content_pipeline", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="edit together, measure the readers, ingest and delete")
    sync = commands.add_parser("sync", help="shuffle and repeat edits between replicas")
    sync.add_argument("--people", type=int, default=4)
    sync.add_argument("--edits", type=int, default=200)
    sync.add_argument("--seed", type=int, default=1)
    errors = commands.add_parser("errors", help="measure reading errors at several noise levels")
    errors.add_argument("--kind", choices=["image", "audio"], default="image")
    errors.add_argument("--noise", default="0.1,0.3,0.5")
    errors.add_argument("--copies", type=int, default=10)
    args = parser.parse_args(argv)
    if args.command == "demo":
        demo()
    elif args.command == "sync":
        if args.people < 2 or args.edits < 0:
            print("need at least 2 people and no negative edits", file=sys.stderr)
            return 2
        print_sync(args.people, args.edits, args.seed)
    else:
        levels = [float(value) for value in args.noise.split(",")]
        if args.copies < 1 or min(levels) < 0:
            print("need at least 1 copy and no negative noise", file=sys.stderr)
            return 2
        print_errors(args.kind, levels, args.copies)
    return 0


if __name__ == "__main__":
    sys.exit(main())
