"""A software bill of materials in CycloneDX form, and a policy that reads it."""

import json
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

ALLOWED = {"MIT", "BSD-3-Clause", "BSD-2-Clause", "Apache-2.0", "PSF-2.0"}


@dataclass(frozen=True)
class Finding:
    component: str
    problem: str
    blocks: bool


def installed(root: str) -> dict[str, Any]:
    """Describe a package and everything it needs, from what is really installed here."""
    found: dict[str, metadata.Distribution] = {}
    waiting = [root]
    while waiting:
        name = waiting.pop().lower().replace("_", "-")
        if name in found:
            continue
        try:
            found[name] = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # an optional extra, or a requirement of another platform
        needs = [r for r in found[name].requires or [] if "extra ==" not in r]
        waiting += [
            "".join(c if c.isalnum() or c in "-_." else " " for c in r).split()[0] for r in needs
        ]
    parts = [
        {
            "name": name,
            "version": dist.version,
            "purl": f"pkg:pypi/{name}@{dist.version}",
            "licenses": [{"license": {"id": dist.metadata.get("License-Expression") or "unknown"}}],
        }
        for name, dist in sorted(found.items())
    ]
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1, "components": parts}


def review(
    bom: dict[str, Any], advisories: dict[str, str], need_hash: bool = True
) -> list[Finding]:
    findings = []
    for part in bom["components"]:
        name = f"{part['name']} {part.get('version', '?')}"
        licences = {entry["license"].get("id", "unknown") for entry in part.get("licenses", [])}
        if part.get("purl") in advisories:
            findings.append(Finding(name, advisories[part["purl"]], True))
        if not part.get("version"):
            findings.append(Finding(name, "no exact version", True))
        if need_hash and not part.get("hashes"):
            findings.append(Finding(name, "no hash, so a swapped file goes unnoticed", True))
        if not licences or licences - ALLOWED:
            odd = ", ".join(sorted(licences - ALLOWED)) or "none"
            findings.append(Finding(name, f"licence needs a look: {odd}", False))
    return findings


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())
