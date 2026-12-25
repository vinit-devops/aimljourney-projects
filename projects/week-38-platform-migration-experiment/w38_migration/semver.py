"""Compare the public functions of two modules and say which version number the change needs."""

import inspect
from dataclasses import dataclass
from functools import total_ordering
from types import ModuleType
from typing import Literal, Self

Bump = Literal["patch", "minor", "major"]
ORDER: tuple[Bump, ...] = ("patch", "minor", "major")


@total_ordering
@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: str) -> Self:
        parts = text.split(".")
        if len(parts) != 3 or not all(p.isascii() and p.isdigit() for p in parts):
            raise ValueError(f"{text!r} isn't a version like 1.4.0")
        if any(len(p) > 1 and p.startswith("0") for p in parts):
            raise ValueError(f"{text!r} has a leading zero")
        return cls(*(int(p) for p in parts))

    def __lt__(self, other: Self) -> bool:
        return (self.major, self.minor, self.patch) < (other.major, other.minor, other.patch)

    def bump_to(self, new: Self) -> Bump:
        if new <= self:
            raise ValueError("a release must have a higher version")
        if new.major != self.major:
            return "major"
        return "minor" if new.minor != self.minor else "patch"


@dataclass(frozen=True)
class Finding:
    bump: Bump
    text: str


def surface(module: ModuleType) -> dict[str, inspect.Signature]:
    """Public functions written in this module. Underscore names are nobody's business."""
    return {
        name: inspect.signature(function)
        for name, function in inspect.getmembers(module, inspect.isfunction)
        if function.__module__ == module.__name__ and not name.startswith("_")
    }


def compare(old: ModuleType, new: ModuleType) -> list[Finding]:
    """List interface changes. Changed behaviour behind the same signature stays invisible here."""
    before, after = surface(old), surface(new)
    findings = [Finding("minor", f"{name}() was added") for name in after.keys() - before.keys()]
    for name, signature in before.items():
        if name not in after:
            findings.append(Finding("major", f"{name}() was removed"))
            continue
        findings += _compare_signatures(name, signature, after[name])
    return sorted(findings, key=lambda f: (-ORDER.index(f.bump), f.text))


def _compare_signatures(name: str, old: inspect.Signature, new: inspect.Signature) -> list[Finding]:
    findings = []
    empty = inspect.Parameter.empty
    for parameter in old.parameters.values():
        other = new.parameters.get(parameter.name)
        if other is None:
            findings.append(Finding("major", f"{name}() lost parameter {parameter.name!r}"))
        elif other.annotation != parameter.annotation:
            findings.append(Finding("major", f"{name}() changed the type of {parameter.name!r}"))
        elif other.kind != parameter.kind:
            findings.append(Finding("major", f"{name}() takes {parameter.name!r} another way"))
        elif parameter.default is not empty and other.default is empty:
            findings.append(Finding("major", f"{name}() now requires {parameter.name!r}"))
    shared = [p for p in new.parameters if p in old.parameters]
    if shared != [p for p in old.parameters if p in new.parameters]:
        findings.append(Finding("major", f"{name}() reordered its parameters"))
    for parameter in new.parameters.values():
        if parameter.name not in old.parameters:
            bump: Bump = "major" if parameter.default is empty else "minor"
            findings.append(Finding(bump, f"{name}() gained parameter {parameter.name!r}"))
    if old.return_annotation != new.return_annotation:
        findings.append(Finding("major", f"{name}() returns another type"))
    return findings


def required_bump(findings: list[Finding]) -> Bump:
    needed = {finding.bump for finding in findings}
    for bump in reversed(ORDER):
        if bump in needed:
            return bump
    return "patch"


def check_release(old: ModuleType, new: ModuleType, old_version: str, new_version: str) -> bool:
    """True if the declared version number promises no more than the interface keeps."""
    declared = Version.parse(old_version).bump_to(Version.parse(new_version))
    return ORDER.index(declared) >= ORDER.index(required_bump(compare(old, new)))
