"""Write the evidence somebody else can check, and check it again later."""

import json
import platform
import sqlite3
from hashlib import sha256
from pathlib import Path

from .verifier import FIXTURES, ROOT, Report, read_json

PACKAGE = Path(__file__).resolve().parent


def file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def code_hashes() -> dict[str, str]:
    """What was tested: every source file and every fixture the verdict depends on."""
    files = sorted(PACKAGE.glob("*.py")) + sorted(FIXTURES.glob("*.json"))
    return {p.relative_to(ROOT).as_posix(): file_hash(p) for p in files}


def write_bundle(report: Report, folder: Path) -> str:
    """Write the files and a manifest. Return the manifest's hash, to be kept somewhere else."""
    folder.mkdir(parents=True, exist_ok=True)
    versions = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version}
    contents = {
        "report.json": report.model_dump() | {"ship": report.ship},
        "risks.json": read_json("risks.json"),
        "tested_code.json": code_hashes(),
        "environment.json": versions,
    }
    for name, value in contents.items():
        (folder / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    manifest = {name: file_hash(folder / name) for name in contents}
    path = folder / "MANIFEST.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return file_hash(path)


def check_bundle(folder: Path, manifest_hash: str | None = None) -> list[str]:
    path = folder / "MANIFEST.json"
    if not path.exists():
        return ["MANIFEST.json is missing"]
    problems: list[str] = []
    if manifest_hash and file_hash(path) != manifest_hash:
        problems.append("the manifest isn't the one that was signed off")
    manifest: dict[str, str] = json.loads(path.read_text())
    present = {p.name for p in folder.iterdir()} - {path.name}
    problems += [f"{name} isn't in the manifest" for name in sorted(present - set(manifest))]
    for name, expected in sorted(manifest.items()):
        if name not in present:
            problems.append(f"{name} is missing")
        elif file_hash(folder / name) != expected:
            problems.append(f"{name} was changed")
    code = folder / "tested_code.json"
    if code.exists() and json.loads(code.read_text()) != code_hashes():
        problems.append("the code or fixtures differ from what was tested")
    return problems
