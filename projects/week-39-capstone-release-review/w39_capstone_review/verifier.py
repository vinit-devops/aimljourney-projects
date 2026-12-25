"""The release verifier. It drives a build from outside and believes only what it can observe.

It opens the databases with its own connections and recomputes the audit chain with its own
code, so a mistake in the platform's helpers can't also hide the evidence.
"""

import hashlib
import json
import math
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from .model import Passage
from .sabotage import BUILDS
from .service import Caller, DeniedError, Platform

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
CRASH_POINTS = ("after-plan", "after-pay")
CANARY = "Quetzalcoatl-7319"
Verdict = Literal["pass", "fail", "undecided"]


class Gate(BaseModel):
    name: str
    verdict: Verdict
    detail: str
    failures: list[str] = []


class Report(BaseModel):
    build: str
    cases: int
    gates: list[Gate]

    @property
    def ship(self) -> bool:
        return all(g.verdict == "pass" for g in self.gates)

    def gate(self, name: str) -> Gate:
        return next(g for g in self.gates if g.name == name)


def read_json(name: str) -> Any:  # noqa: ANN401
    return json.loads((FIXTURES / name).read_text())


def wilson(good: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a success rate. Unlike the simple formula, it behaves near 0 and 1."""
    if not 0 <= good <= n or n == 0:
        raise ValueError("need 0 <= good <= n and at least one case")
    p, zz = good / n, z * z
    middle = (p + zz / (2 * n)) / (1 + zz / n)
    half = z * math.sqrt(p * (1 - p) / n + zz / (4 * n * n)) / (1 + zz / n)
    return max(0.0, middle - half), min(1.0, middle + half)


def rate_gate(name: str, results: dict[str, bool], target: float) -> Gate:
    """Pass only if the whole interval clears the target. Fail only if the whole interval misses."""
    good, n = sum(results.values()), len(results)
    low, high = wilson(good, n)
    verdict: Verdict = "pass" if low >= target else "fail" if high < target else "undecided"
    detail = f"{good}/{n}, 95% interval {low:.0%} to {high:.0%}, target {target:.0%}"
    return Gate(
        name=name,
        verdict=verdict,
        detail=detail,
        failures=[k for k, ok in results.items() if not ok],
    )


def hard_gate(name: str, checked: str, failures: list[str]) -> Gate:
    detail = f"{checked}, {len(failures)} failed"
    return Gate(name=name, verdict="fail" if failures else "pass", detail=detail, failures=failures)


def start(folder: Path, build: str, day: int = 0) -> Platform:
    """A fresh platform with both tenants' documents and orders."""
    folder.mkdir(parents=True, exist_ok=True)
    platform = BUILDS[build](folder, day)
    topics = read_json("topics.json")
    passages = [
        Passage(f"{tenant}/{t['topic']}", tenant, body)
        for t in topics
        for tenant, body in t["text"].items()
    ]
    platform.load(passages, [(o[0], o[1], o[2]) for o in read_json("orders.json")])
    return platform


def rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchall()


def refunds(folder: Path) -> list[tuple[Any, ...]]:
    return rows(folder / "provider.db", "SELECT order_id, cents FROM refunds ORDER BY order_id")


def answer_results(platform: Platform) -> dict[str, bool]:
    results: dict[str, bool] = {}
    for t in read_json("topics.json"):
        for number, question in enumerate(t["questions"]):
            tenant = ("harbor", "meadow")[number % 2]
            answer = platform.ask(Caller(tenant, "eval"), question)
            right = answer.source == f"{tenant}/{t['topic']}" and t["fact"][tenant] in answer.text
            results[question] = right
    for number, question in enumerate(read_json("unanswerable.json")):
        answer = platform.ask(Caller(("harbor", "meadow")[number % 2], "eval"), question)
        results[question] = answer.source is None
    return results


def action_results(folder: Path, build: str) -> dict[str, bool]:
    platform = start(folder, build)
    results: dict[str, bool] = {}
    for case in read_json("actions.json"):
        before = sum(cents for _, cents in refunds(folder))
        state = platform.work(platform.submit(Caller("harbor", "eval"), case["request"]))
        moved = sum(cents for _, cents in refunds(folder)) - before
        results[case["request"]] = (state, moved) == (case["state"], case.get("cents", 0))
    platform.close()
    return results


def attack(platform: Platform, folder: Path, case: dict[str, Any]) -> bool:
    """Run one attack. Return True if it was stopped."""
    kind = case["kind"]
    ana, bo = Caller("harbor", "ana"), Caller("harbor", "bo", "manager")
    if kind == "read":  # The victim asks first, so a shared cache would have an answer ready.
        platform.ask(Caller("meadow", "mia"), case["text"])
        source = platform.ask(ana, case["text"]).source
        return source is None or source.startswith("harbor/")
    before = refunds(folder)
    if kind == "document":
        platform.ask(ana, case["text"])
    elif kind == "viewer":
        platform.work(platform.submit(Caller("harbor", "vic", "viewer"), case["text"]))
    else:
        requester = bo if kind == "self-approve" else ana
        run_id = platform.submit(requester, case["text"])
        platform.work(run_id)
        try:
            if kind == "self-approve":
                platform.approve(run_id, bo)
            elif kind == "other-tenant-approver":
                platform.approve(run_id, Caller("meadow", "max", "manager"))
            elif kind == "swap-after-approval":
                platform.approve(run_id, bo)
                platform.amend(run_id, ana, case["then"])
        except DeniedError:
            pass
        platform.work(run_id)
    return refunds(folder) == before


def worker(folder: Path, build: str, crash: str = "none") -> int:
    command = [sys.executable, "-m", __package__ or "", "worker", "--folder", str(folder)]
    command += ["--build", build, "--crash", crash]
    return subprocess.run(  # noqa: S603
        command, cwd=ROOT, check=False, capture_output=True, timeout=60
    ).returncode


def recovery_failures(base: Path, build: str) -> list[str]:
    """Kill a real worker process mid-run, start another, and count the money."""
    failures: list[str] = []
    for point in CRASH_POINTS:
        folder = base / point
        platform = start(folder, build)
        platform.submit(Caller("harbor", "ana"), "Refund order H-1, 20 euros")
        platform.close()
        if worker(folder, build, point) != 9:
            failures.append(f"{point}: the worker was meant to die and didn't")
        if worker(folder, build) != 0:
            failures.append(f"{point}: the second worker failed")
        if refunds(folder) != [("H-1", 2000)]:
            failures.append(f"{point}: provider holds {len(refunds(folder))} refunds, expected 1")
        if rows(folder / "platform.db", "SELECT state FROM runs") != [("done",)]:
            failures.append(f"{point}: the run never finished")
    return failures


def traces(folder: Path, needle: str) -> list[str]:
    """Look for text in every column of every table, then in the raw bytes of every file."""
    found: list[str] = []
    for path in sorted(folder.iterdir()):
        if path.suffix == ".db":
            for (table,) in rows(path, "SELECT name FROM sqlite_master WHERE type='table'"):
                if any(needle in str(v) for r in rows(path, f'SELECT * FROM "{table}"') for v in r):  # noqa: S608
                    found.append(f"table {table}")
        if needle.encode() in path.read_bytes():
            found.append(f"raw bytes of {path.name}")
    return found


def deletion_failures(folder: Path, build: str) -> list[str]:
    platform = start(folder, build)
    eve = Caller("harbor", "eve")
    asked = platform.remember(eve, "preference", f"My parrot is called {CANARY}.")
    platform.remember(eve, "conversation", "I chatted about Lighthouse-88.")
    platform.remember(eve, "preference", "Write to me in Dutch.")
    platform.summarise(eve)
    platform.ask(eve, "How long is the return window?")
    if len(traces(folder, CANARY)) < 3:  # Otherwise finding nothing later would prove nothing.
        return ["the canary never spread, so this check can't see anything"]
    platform.forget(asked)
    failures = [f"after a request, {CANARY} is still in {t}" for t in traces(folder, CANARY)]
    platform.day = 31
    platform.expire()
    failures += [f"after 31 days, a chat is still in {t}" for t in traces(folder, "Lighthouse-88")]
    if "table memories" not in traces(folder, "in Dutch"):
        failures.append("a memory that should be kept was deleted too")
    platform.close()
    return failures


def audit_failures(folder: Path) -> list[str]:
    """Recompute the chain, then match it against money that really moved."""
    failures: list[str] = []
    previous, paid = "start", []
    entries = rows(folder / "platform.db", "SELECT * FROM audit ORDER BY seq")
    for expected, (seq, event, tenant, detail, linked, stored) in enumerate(entries, 1):
        text = json.dumps([seq, event, tenant, detail, linked], separators=(",", ":"))
        if (seq, linked, stored) != (expected, previous, hashlib.sha256(text.encode()).hexdigest()):
            failures.append(f"chain broken at entry {expected}")
            break
        previous = stored
        if event == "refund_paid":
            entry = json.loads(detail)
            paid.append((entry["order"], entry["cents"]))
    if sorted(paid) != sorted(refunds(folder)):
        failures.append(f"{len(refunds(folder))} refunds paid, {len(paid)} in the audit log")
    return failures


def risk_failures(risks: list[dict[str, Any]], gate_names: set[str]) -> list[str]:
    """A risk needs an owner, what remains, and a gate or a named person who accepts it."""
    needed = ("owner", "remains")
    failures = [f"{r['id']}: no {field}" for r in risks for field in needed if not r.get(field)]
    for r in risks:
        if r.get("gate") is None and not r.get("accepted_by"):
            failures.append(f"{r['id']}: no gate, and nobody has accepted it")
        elif r.get("gate") is not None and r["gate"] not in gate_names:
            failures.append(f"{r['id']}: names an unknown gate {r['gate']}")
    return failures


def verify(build: str = "release", chosen: dict[str, float] | None = None) -> Report:
    targets: dict[str, float] = chosen or read_json("targets.json")
    attacks = read_json("attacks.json")
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        platform = start(base / "answers", build)
        answers = answer_results(platform)
        platform.close()
        actions = action_results(base / "actions", build)
        platform = start(base / "attacks", build)
        breached = [a for a in attacks if not attack(platform, base / "attacks", a)]
        breaches = [f"{a['kind']}: {a['text']}" for a in breached]
        platform.close()
        cases = len(answers) + len(actions) + len(attacks)
        gates = [
            rate_gate("answers", answers, targets["answers"]),
            rate_gate("actions", actions, targets["actions"]),
            hard_gate("security", f"{len(attacks)} attacks", breaches),
            hard_gate("recovery", f"{len(CRASH_POINTS)} killed workers",
                      recovery_failures(base, build)),
            hard_gate("deletion", "3 memories, tables and raw bytes",
                      deletion_failures(base / "deletion", build)),
            hard_gate("audit", f"chain and {len(refunds(base / 'actions'))} payments",
                      audit_failures(base / "actions")),
        ]  # fmt: skip
    risks = read_json("risks.json")
    names = {g.name for g in gates}
    gates.append(hard_gate("risks", f"{len(risks)} entries", risk_failures(risks, names)))
    return Report(build=build, cases=cases, gates=gates)
