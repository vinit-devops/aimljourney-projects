"""Architecture rules from AGENTS.md, checked on the syntax tree before any code runs."""

import ast
import re
from pathlib import Path

LAYERS = {
    "domain": frozenset[str](),
    "services": frozenset({"domain"}),
    "adapters": frozenset({"domain", "services"}),
    "__init__": frozenset[str](),
}
# Names, not only modules: `from dataclasses import sys` is a real way to reach the system.
LIBRARIES = {
    "collections.abc": {"Callable", "Iterable", "Iterator", "Mapping", "Sequence"},
    "dataclasses": {"dataclass", "field", "replace"},
    "typing": {"Literal", "NamedTuple", "Protocol", "Self"},
}
FRAMES = {"gi_frame", "cr_frame", "ag_frame", "tb_frame"}
FORBIDDEN = {
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "getattr",
    "setattr",
    "globals",
    "vars",
    "breakpoint",
}


def _bad_imports(node: ast.Import | ast.ImportFrom, layer: str) -> list[str]:
    names = [alias.name for alias in node.names]
    if isinstance(node, ast.Import):
        return names
    if node.level == 0:
        allowed = LIBRARIES.get(node.module or "", set())
        return [f"{node.module}.{name}" for name in names if name not in allowed]
    # `from . import domain` names the layer in the list, `from .domain import x` in the module.
    layers = [node.module] if node.module else names
    return [f".{name}" for name in layers if node.level > 1 or name not in LAYERS[layer]]


def check_module(name: str, source: str) -> list[str]:
    """Return one line per broken rule, with a line number and what to do."""
    if name not in LAYERS:
        return [f"{name}.py: unknown layer, use {', '.join(k for k in LAYERS if k[0] != '_')}"]
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"{name}.py:{exc.lineno}: {exc.msg}"]
    problems: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        match node:
            case ast.Import() | ast.ImportFrom():
                bad = _bad_imports(node, name)
                problems += [(node.lineno, f"{name} may not import {module}") for module in bad]
            case ast.Name(id=used):
                if used in FORBIDDEN or (used == "print" and name != "adapters"):
                    problems.append((node.lineno, f"{name} may not use {used}"))
                elif used.startswith("__"):
                    problems.append((node.lineno, f"{used} is not allowed"))
            case ast.Attribute(attr=used) if used.startswith("__") or used in FRAMES:
                problems.append((node.lineno, f"{used} is not allowed"))
            case ast.MatchClass(kwd_attrs=used) if any(u.startswith("__") for u in used):
                problems.append((node.cls.lineno, "double underscores are not allowed in patterns"))
            case ast.FunctionDef(name=function) if function.startswith("__"):
                if function != "__init__":  # An __eq__ that always agrees would pass any check.
                    problems.append((node.lineno, f"defining {function} is not allowed"))
            case ast.FunctionDef(name=function) if not function.startswith("_"):
                arguments = [a for a in node.args.args + node.args.kwonlyargs if a.arg != "self"]
                if node.returns is None or any(a.annotation is None for a in arguments):
                    problems.append((node.lineno, f"{function} needs type annotations"))
    return [f"{name}.py:{line}: {text}" for line, text in sorted(problems)]


def check_package(root: Path) -> list[str]:
    files = sorted((root / "stockroom").rglob("*.py"))
    return [p for f in files for p in check_module(f.stem, f.read_text())]


def check_guide(root: Path) -> list[str]:
    """A guide that names files which no longer exist sends every agent the wrong way."""
    named = re.findall(r"`([\w./-]+\.(?:py|md))`", (root / "AGENTS.md").read_text())
    return [f"AGENTS.md names a missing file: {n}" for n in named if not (root / n).exists()]
