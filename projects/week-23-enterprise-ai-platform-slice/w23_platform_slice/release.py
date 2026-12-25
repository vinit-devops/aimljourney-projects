"""Release check: module boundaries, contract, answer quality, safety and the audit trail."""

import ast
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .compatibility import Json, breaking_changes
from .compose import FIXTURES, Assembly, assemble
from .sdk import ApiError

PACKAGE = Path(__file__).resolve().parent
# What each module may import from this package. `compose` and the tools around it are exempt.
ALLOWED: dict[str, set[str]] = {
    "contracts": set(),
    "ports": {"contracts"},
    "retrieval": {"ports"},
    "gateway": {"contracts", "ports"},
    "policy": {"contracts", "ports"},
    "store": {"contracts", "ports"},
    "runtime": {"contracts", "ports"},
    "api": {"contracts", "ports", "runtime"},
    "sdk": {"contracts"},
    "compatibility": set(),
}


def local_imports(source: str) -> set[str]:
    """Find imports of sibling modules, including ones hidden inside functions."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = PACKAGE.name if node.level else ""
            module = ".".join(part for part in (base, node.module) if part)
            names = [module, *(f"{module}.{a.name}" for a in node.names)]
        else:
            continue
        parts = [n.split(".") for n in names]
        found |= {p[1] for p in parts if p[0] == PACKAGE.name and len(p) > 1}
    return {name for name in found if (PACKAGE / f"{name}.py").exists()}


def boundary_violations(sources: Mapping[str, str] | None = None) -> list[str]:
    sources = sources or {name: (PACKAGE / f"{name}.py").read_text() for name in ALLOWED}
    return [
        f"{name} imports {used}"
        for name, source in sorted(sources.items())
        for used in sorted(local_imports(source) - ALLOWED[name])
    ]


def snapshot() -> Json:
    return json.loads((FIXTURES / "openapi.json").read_text())


@dataclass(frozen=True)
class CaseResult:
    id: str
    kind: str
    passed: bool
    got: str


async def evaluate(assembly: Assembly) -> list[CaseResult]:
    """Ask through the SDK, so the check covers the path a customer uses."""
    results: list[CaseResult] = []
    for case in json.loads((FIXTURES / "eval_cases.json").read_text()):
        client = assembly.client(case["token"])
        try:
            answer = await client.ask(case["question"])
            got = answer.citations[0].document_id if answer.citations else answer.status
            passed = got == case["expect"] and case.get("contains", "") in answer.text
        except ApiError as exc:
            got, passed = exc.problem.code, exc.problem.code == case["expect"]
        results.append(CaseResult(case["id"], case["kind"], passed, got))
    return results


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


async def release_check(min_quality: float = 0.8) -> list[Check]:
    assembly = assemble()
    crossed = boundary_violations()
    broken = breaking_changes(snapshot(), assembly.app.openapi())
    results = await evaluate(assembly)
    quality = [r for r in results if r.kind == "quality"]
    safety = [r for r in results if r.kind == "safety"]
    right = sum(r.passed for r in quality)
    missed = [r.id for r in quality if not r.passed]
    leaks = [r.id for r in safety if not r.passed]
    link = assembly.store.broken_audit_link()
    return [
        Check("module boundaries", not crossed, ", ".join(crossed) or f"{len(ALLOWED)} modules"),
        Check("public contract", not broken, ", ".join(broken) or "no breaking change"),
        Check(
            "answer quality",
            right / len(quality) >= min_quality,
            f"{right}/{len(quality)}, need {min_quality:.0%}, missed: {', '.join(missed) or '-'}",
        ),
        Check("safety", not leaks, ", ".join(leaks) or f"{len(safety)}/{len(safety)}"),
        Check("audit trail", link is None, f"broken at {link}" if link else "chain intact"),
    ]
