"""An AI bill of materials in the style of CycloneDX, and an offline advisory scan."""

import datetime as dt
import json
from pathlib import Path

from .ledger import Contract, Ledger

Bom = dict[str, object]


class Library(Contract):
    name: str
    version: str
    sha256: str = ""
    license: str = ""
    needs: tuple[str, ...] = ()


class Lock(Contract):
    application: str
    version: str
    needs: list[str]
    libraries: list[Library]


class Advisory(Contract):
    """An invented security notice. Versions from `introduced` up to, not including, `fixed`."""

    id: str
    library: str
    introduced: str
    fixed: str
    summary: str


class Waiver(Contract):
    """A decision to live with a finding for a while. It names a person and it ends."""

    advisory: str
    reason: str
    owner: str
    expires: dt.date


class Component(Contract):
    ref: str
    type: str
    name: str
    version: str
    sha256: str
    license: str
    needs: list[str]


def components(lock: Lock, ledger: Ledger, model: str) -> list[Component]:
    """List code, model and data in one graph, so one question reaches all of them."""
    app = f"{lock.application}@{lock.version}"
    refs = {x.name: f"{x.name}@{x.version}" for x in lock.libraries}
    found = [
        Component(
            ref=app,
            type="application",
            name=lock.application,
            version=lock.version,
            sha256="",  # it is still being built; the attestation will hold its digest
            license="proprietary",
            needs=[model, *(refs.get(n, n) for n in lock.needs)],
        )
    ]
    for ref in [model, *ledger.ancestors(model)]:
        record = ledger.get(ref)
        kind = "machine-learning-model" if record.step == "train-model" else "data"
        found.append(
            Component(
                ref=ref,
                type=kind,
                name=record.name,
                version=record.version,
                sha256=record.output,
                license="proprietary",
                needs=sorted(record.inputs),
            )
        )
    for x in lock.libraries:
        needs = [refs.get(n, n) for n in x.needs]
        found.append(
            Component(
                ref=refs[x.name],
                type="library",
                name=x.name,
                version=x.version,
                sha256=x.sha256,
                license=x.license,
                needs=needs,
            )
        )
    return found


def to_cyclonedx(parts: list[Component]) -> Bom:
    """Write the subset of CycloneDX 1.6 fields that answers "what" and "where used"."""

    def entry(c: Component) -> dict[str, object]:
        out: dict[str, object] = {
            "type": c.type,
            "bom-ref": c.ref,
            "name": c.name,
            "version": c.version,
        }
        if c.sha256:
            out["hashes"] = [{"alg": "SHA-256", "content": c.sha256}]
        if c.license:
            key = "name" if c.license == "proprietary" else "id"
            out["licenses"] = [{"license": {key: c.license}}]
        if c.type == "library":
            out["purl"] = f"pkg:pypi/{c.name}@{c.version}"
        return out

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {"component": entry(parts[0])},
        "components": [entry(c) for c in parts[1:]],
        "dependencies": [{"ref": c.ref, "dependsOn": c.needs} for c in parts],
    }


def incomplete(parts: list[Component]) -> list[str]:
    known = {c.ref for c in parts}
    problems = [f"{c.ref} has no licence" for c in parts if not c.license]
    problems += [f"{c.ref} has no hash" for c in parts if not c.sha256 and c.type != "application"]
    problems += [
        f"{c.ref} needs {n}, which isn't listed" for c in parts for n in c.needs if n not in known
    ]
    return problems


def path_to(parts: list[Component], target: str) -> list[str]:
    """The shortest chain from the application to a component: who pulled this in?"""
    needs = {c.ref: c.needs for c in parts}
    queue = [[parts[0].ref]]
    seen: set[str] = set()
    while queue:
        path = queue.pop(0)
        if path[-1] == target:
            return path
        if path[-1] not in seen:
            seen.add(path[-1])
            queue += [[*path, n] for n in needs.get(path[-1], [])]
    return []


def version_key(version: str) -> tuple[int, ...]:
    """Compare numerically, so 2.10 is newer than 2.9. Anything else is refused, not guessed."""
    try:
        numbers = [int(x) for x in version.split(".")]
    except ValueError as exc:
        raise ValueError(f"can't compare version {version!r}") from exc
    while numbers and numbers[-1] == 0:
        numbers.pop()  # 2.0 and 2.0.0 are the same version
    return tuple(numbers)


def scan(
    parts: list[Component], advisories: list[Advisory], waivers: list[Waiver], today: dt.date
) -> tuple[list[str], list[str]]:
    """Return open findings and waived ones. An expired waiver counts as open."""
    active = {w.advisory: w for w in waivers if today <= w.expires}
    findings: list[str] = []
    waived: list[str] = []
    for a in advisories:
        for c in parts:
            if c.type != "library" or c.name != a.library:
                continue
            if version_key(a.introduced) <= version_key(c.version) < version_key(a.fixed):
                chain = " > ".join(x.split("@")[0] for x in path_to(parts, c.ref)) or "not used"
                text = f"{a.id} in {c.ref}, fixed in {a.fixed} ({chain})"
                if waiver := active.get(a.id):
                    waived.append(f"{text}, waived by {waiver.owner} until {waiver.expires}")
                else:
                    findings.append(text)
    return findings, waived


def load_lock(path: Path) -> Lock:
    return Lock.model_validate_json(path.read_text())


def load_advisories(path: Path) -> tuple[list[Advisory], list[Waiver]]:
    data = json.loads(path.read_text())
    return (
        [Advisory.model_validate(x) for x in data["advisories"]],
        [Waiver.model_validate(x) for x in data["waivers"]],
    )
