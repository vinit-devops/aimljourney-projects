"""Build a release, check it, and connect every check to a threat somebody owns."""

import datetime as dt
import json
import os
import secrets
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .attest import NotTrusted, build_archive, make_statement, sign, verify
from .bom import Component, components, incomplete, load_advisories, load_lock, scan, to_cyclonedx
from .data import CODE, STEPS, build_dataset, load_rows, synthetic_policy, train_model
from .ledger import Contract, Ledger, LedgerError, canonical, digest

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
DATASET, MODEL = "tickets@2", "router-model@2"


class Threat(Contract):
    """One risk, described through the four functions of the NIST AI RMF."""

    id: str
    threat: str
    govern: str  # who answers for it
    map: str  # where in this system it applies
    measure: str  # the check that gathers evidence, or empty
    manage: str  # what happens when the check fails, or why the risk is accepted


@dataclass(frozen=True)
class Check:
    name: str
    problems: list[str]
    note: str = ""


@dataclass(frozen=True)
class Release:
    parts: list[Component]
    archive: bytes
    envelope: dict[str, object]
    key: bytes
    materials: dict[str, str]


def fill_ledger(root: Path) -> Ledger:
    """Import the source files and build two versions of the dataset and the model."""
    ledger = Ledger(root)
    for path in sorted((FIXTURES / "raw").glob("*.csv")):
        ledger.import_file(f"raw-{path.stem}", "1", path.read_bytes())
    ledger.import_file("synthetic-a", "1", (FIXTURES / "synthetic/a.jsonl").read_bytes())
    first, second = ["raw-january@1"], ["raw-january@1", "raw-february@1", "synthetic-a@1"]
    ledger.derive("tickets", "1", "build-dataset", build_dataset, CODE, first)
    # The customer behind ticket-007 asked for deletion before version 2 was built.
    ledger.derive(
        "tickets", "2", "build-dataset", build_dataset, CODE, second, exclude=["ticket-007"]
    )
    for version in ("1", "2"):
        source = [f"tickets@{version}"]
        ledger.derive("router-model", version, "train-model", train_model, CODE, source)
    return ledger


def release_folder(folder: Path, ledger: Ledger, parts: list[Component]) -> None:
    folder.mkdir()
    (folder / "model.json").write_bytes(ledger.read(ledger.get(MODEL).output))
    (folder / "bom.json").write_bytes(canonical(to_cyclonedx(parts)))


def build_release(ledger: Ledger, lock_name: str) -> Release:
    parts = components(load_lock(FIXTURES / f"{lock_name}.json"), ledger, MODEL)
    materials = {ref: ledger.get(ref).output for ref in [MODEL, *ledger.ancestors(MODEL)]}
    with tempfile.TemporaryDirectory() as scratch:
        release_folder(Path(scratch) / "out", ledger, parts)
        archive = build_archive(Path(scratch) / "out")
    key = secrets.token_bytes(32)
    statement = make_statement("ticket-router.tar", digest(archive), materials)
    return Release(parts, archive, sign(statement, key), key, materials)


def rebuild(
    ledger: Ledger, release: Release, pack: Callable[[Path], bytes], when: int = 1_700_000_000
) -> bytes:
    """Pack the same content again, as if the files had been written at another time."""
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "again"
        release_folder(folder, ledger, release.parts)
        for path in [folder, *folder.iterdir()]:
            os.utime(path, (when, when))
        return pack(folder)


def run_checks(ledger: Ledger, release: Release, today: dt.date) -> list[Check]:
    def reproduced(ref: str) -> list[str]:
        try:
            same = ledger.reproduce(ref, STEPS, CODE)
        except LedgerError as exc:
            return [str(exc)]
        return [] if same else [f"{ref} came out different"]

    rows = load_rows(ledger.read(ledger.get(DATASET).output))
    findings, waived = scan(release.parts, *load_advisories(FIXTURES / "advisories.json"), today)
    try:
        verify(release.envelope, release.key, release.archive, release.materials)
        untrusted = []
    except NotTrusted as exc:
        untrusted = [str(exc)]
    same = rebuild(ledger, release, build_archive) == release.archive
    refs = [r.ref for r in ledger.all() if r.step != "import"]
    return [
        Check("reproducible-data", [p for ref in refs for p in reproduced(ref)]),
        Check("synthetic-policy", synthetic_policy(rows)),
        Check("bom-complete", incomplete(release.parts)),
        Check("advisories", findings, "; ".join(waived)),
        Check("provenance", untrusted),
        Check("reproducible-archive", [] if same else ["a second build differs"]),
    ]


def load_threats() -> list[Threat]:
    data = json.loads((FIXTURES / "threats.json").read_text())
    return [Threat.model_validate(x) for x in data]


def threat_status(threat: Threat, checks: list[Check]) -> str:
    if not threat.measure:
        return "accepted"
    check = next((c for c in checks if c.name == threat.measure), None)
    if check is None:
        raise ValueError(f"{threat.id} relies on an unknown check: {threat.measure}")
    return "OPEN" if check.problems else "controlled"
