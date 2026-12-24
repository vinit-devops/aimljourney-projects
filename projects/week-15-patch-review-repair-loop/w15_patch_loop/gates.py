"""Three independent judges of a patch: path policy, tests and a rule-based reviewer."""

import ast
import hashlib
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .tasks import Attempt

DISCOVER = ("-s", "checks", "-t", ".", "-p", "check_*.py")


@dataclass(frozen=True)
class Verdict:
    ok: bool
    findings: list[str]
    fingerprint: str = ""


def path_policy(attempt: Attempt) -> Verdict:
    """The agent may write modules in shop/. It may never touch the checks that judge it."""
    findings = [
        f"{name} is outside shop/"
        for name in attempt.files
        if ".." in PurePosixPath(name).parts
        or PurePosixPath(name).parts[0] != "shop"
        or not name.endswith(".py")
    ]
    return _verdict("policy", findings)


def run_checks(folder: Path) -> Verdict:
    """Run the whole suite in another process, so a crash or endless loop can't stop the loop."""
    try:
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-B", "-m", "unittest", "discover", *DISCOVER],
            cwd=folder,
            env={"PATH": os.environ["PATH"], "PYTHONHASHSEED": "0"},
            text=True,
            capture_output=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired:
        return _verdict("tests", ["the checks ran for more than 20 seconds"])
    if result.returncode == 0:
        return Verdict(True, [])
    errors = re.findall(r"^\w*(?:Error|Exception)\b.*$", result.stderr, flags=re.M)
    return _verdict("tests", list(dict.fromkeys(errors)) or ["the checks failed without a reason"])


def review(files: dict[str, str]) -> Verdict:
    """A deterministic stand-in for a review agent. It reads syntax and knows four house rules."""
    findings: list[str] = []
    for name, text in files.items():
        for node in ast.walk(ast.parse(text)):
            where = f"{name}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                if ast.get_docstring(node) is None:
                    findings.append(f"{where} public function {node.name} has no docstring")
                if node.returns is None:
                    findings.append(f"{where} {node.name} has no return type")
            elif isinstance(node, ast.Constant) and isinstance(node.value, float):
                findings.append(f"{where} float {node.value} in money code, use integer cents")
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print":
                findings.append(f"{where} leftover print call")
    return _verdict("review", sorted(findings))


def _verdict(gate: str, findings: list[str]) -> Verdict:
    # Two attempts with the same fingerprint failed in the same way: no progress was made.
    text = "\n".join([gate, *findings])
    fingerprint = hashlib.sha256(text.encode()).hexdigest()[:12] if findings else ""
    return Verdict(not findings, findings, fingerprint)
