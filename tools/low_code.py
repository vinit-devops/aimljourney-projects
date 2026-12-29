"""Check the low-code track and build its catalog. The Python projects are not touched.

    uv run python tools/low_code.py                  # static checks, offline, no Docker
    uv run python tools/low_code.py --write          # rebuild low-code/catalog.json and the index
    uv run python tools/low_code.py --run week-03    # run the lab and its faults, save evidence

The track is released in parts. low-code/release.json names the weeks that are published and the
number of labs. The check fails if the folders and that file disagree, so coverage can't be claimed
by accident.

A lab's evidence.json says what was really run, when, and with which images. It stops being valid
when the lab's files or images change, so a stale claim fails the static check.
"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parent.parent
TRACK = ROOT / "low-code"
REPOSITORY = "https://github.com/vinit-devops/aimljourney-projects"
START, END = "<!-- index:start -->", "<!-- index:end -->"
HEADINGS = [
    "The problem",
    "What you will learn",
    "Architecture",
    "Tools and versions",
    "Set up",
    "Run it",
    "Experiments",
    "Failure modes",
    "Verify your work",
    "What is real and what is simulated",
    "Cost, data and cleanup",
    "References",
]
PLACEHOLDER = re.compile(r"\b(TODO|FIXME|TBD|lorem ipsum|coming soon)\b", re.I)
SECRET = re.compile(
    r"AKIA[0-9A-Z]{16}|\bsk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abpr]-[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[\w-]{15,}\.eyJ[\w-]{15,}"
)
EMAIL = re.compile(r"[\w.+-]+@([\w-]+\.)+[a-z]{2,}", re.I)
LAB_HOSTS = {"mock", "opa", "qdrant", "node", "stub", "opensearch", "llama", "litellm"}
BLOCKED_NODES = {"executeCommand", "ssh", "localFileTrigger", "webhook", "emailSend"}
Text = Annotated[str, Field(min_length=3)]
EFFORT = {
    "visual": "Visual: nothing to write",
    "configure": "Configure: edit prepared settings, YAML or SQL",
    "extend": "Configure, with optional code extensions",
}
HOSTING = {
    "local": "Your computer (Docker)",
    "aws": "AWS account, charges possible",
    "kubernetes": "Kubernetes cluster",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Outcome(Strict):
    topic: Text
    outcome: Text
    check: Text


class Release(Strict):
    weeks: Annotated[list[Annotated[int, Field(ge=1, le=40)]], Field(min_length=1)]
    labs: Annotated[int, Field(ge=1)]


class Lab(Strict):
    id: Annotated[str, Field(pattern=r"^week-\d\d-[a-z0-9-]+$")]
    week: Annotated[int, Field(ge=1, le=40)]
    order: Annotated[int, Field(ge=1, le=5)] = 1
    title: Annotated[str, Field(min_length=8, max_length=80)]
    summary: Annotated[str, Field(min_length=60, max_length=240)]
    difficulty: Literal["beginner", "intermediate", "advanced"]
    hours: Annotated[list[int], Field(min_length=2, max_length=2)]
    effort: Literal["visual", "configure", "extend"]
    effort_note: Text
    hosting: Annotated[list[Literal["local", "aws", "kubernetes"]], Field(min_length=1)]
    tools: Annotated[list[Text], Field(min_length=1, max_length=5)]
    concepts: Annotated[list[Text], Field(min_length=3, max_length=7)]
    outcomes: Annotated[list[Outcome], Field(min_length=3)]
    simulated: Text
    not_run: list[Text] = []

    @model_validator(mode="after")
    def consistent(self) -> "Lab":
        if self.id[5:7] != f"{self.week:02d}":
            raise ValueError("id and week must agree")
        if not 0 < self.hours[0] <= self.hours[1]:
            raise ValueError("hours must be an increasing positive range")
        if self.hosting != ["local"] and not self.not_run:
            raise ValueError("a cloud or cluster route must be listed in not_run")
        return self


def load(prefixes: list[str] | None = None) -> list[Lab]:
    """Read every lab, or only those whose id starts with one of the prefixes."""
    labs: list[Lab] = []
    for folder in sorted(TRACK.glob("week-*")):
        if prefixes and not any(folder.name.startswith(prefix) for prefix in prefixes):
            continue
        try:
            lab = Lab.model_validate_json((folder / "project.json").read_text())
        except (OSError, ValidationError) as exc:
            raise SystemExit(f"{folder.name}/project.json: {exc}") from exc
        if lab.id != folder.name:
            raise SystemExit(f"{folder.name}: id does not match its folder")
        labs.append(lab)
    labs.sort(key=lambda x: (x.week, x.order))
    if len({(x.week, x.order) for x in labs}) != len(labs):
        raise SystemExit("two labs share the same week and order")
    return labs


def files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())


def fingerprint(folder: Path) -> str:
    """Hash of everything that affects a run. Prose and metadata may change without a new run."""
    digest = hashlib.sha256()
    for path in files(folder):
        name = path.relative_to(folder).as_posix()
        if name not in {"README.md", "project.json", "evidence.json"}:
            digest.update(f"{name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


def steps(folder: Path) -> list[list[str]]:
    lines = (folder / "steps.txt").read_text().splitlines()
    found = [line.split() for line in lines if line.strip() and not line.startswith("#")]
    for step in found:  # look behind the prefixes: `fails flow x`, `save file.txt opa test policy`
        while step[0] in {"fails", "save", "outcome"}:
            del step[: 1 if step[0] == "fails" else 2]
    return found


def images(folder: Path) -> dict[str, str]:
    """Compose service to pinned image, for the services this lab runs."""
    pins: dict[str, str] = {}
    anchors: dict[str, str] = {}
    service = ""
    for line in (TRACK / "compose.yaml").read_text().splitlines():
        if match := re.match(r"  ([a-z0-9-]+):(?: &[\w-]+)?$", line):
            service = match[1]
        elif match := re.match(r"    image: (?:&([\w-]+) )?(\S+)$", line):
            anchor, image = match[1], match[2]
            if anchor:
                anchors[anchor] = image
            pins[service] = anchors[image[1:]] if image.startswith("*") else image
    used = {"flow": ["n8n"], "sql": ["duckdb"], "node": ["node"], "opa": ["opa"]}
    used |= {"structurizr": ["structurizr"], "psql": ["postgres"], "kafka-topic": ["kafka"]}
    same_name = ("curl", "promptfoo", "git", "dvc", "onnx", "cosign", "k6")
    used |= {"check": ["node"]} | {n: [n] for n in same_name}
    names = {
        n for verb, *args in steps(folder) for n in (args if verb == "up" else used.get(verb, []))
    }
    # A model file counts like an image: changing it makes the evidence stale.
    kinds = {".env", ".yaml", ".json"}
    settings = "".join(p.read_text() for p in files(folder) if p.suffix in kinds)
    listed = [x.split() for x in (TRACK / "models.txt").read_text().splitlines() if x[:1] != "#"]
    models = {f"model {x[0]}": x[3] for x in listed if x[0] in settings}
    # So does the supplied program that a step runs.
    helpers = {"check": "checks.mjs", "onnx": "images/onnx/onnx_lab.py"}
    supplied = {
        f"program {helpers[verb]}": hashlib.sha256((TRACK / helpers[verb]).read_bytes()).hexdigest()
        for verb, *_ in steps(folder)
        if verb in helpers
    }
    return {name: pins[name] for name in sorted(names)} | models | supplied


def checks(path: Path) -> dict[str, str]:
    with path.open(newline="") as handle:
        return {row["check"]: row["result"] for row in csv.DictReader(handle)}


def strings(value: object) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return [value] if isinstance(value, str) else []


def check_workflow(path: Path, name: str) -> list[str]:
    """An exported n8n workflow must be safe to share and must call only lab services."""
    data = json.loads(path.read_text())
    errors = [
        f"{name}: remove '{key}' from the export"
        for key in ("pinData", "staticData", "meta", "shared", "tags", "versionId")
        if data.get(key)
    ]
    if not re.fullmatch(r"[A-Za-z0-9]{16}", str(data.get("id", ""))):
        errors.append(f"{name}: needs a fixed 16-character id so it can be run by name")
    if data.get("active"):
        errors.append(f"{name}: must be inactive")
    kinds = [n["type"].rpartition(".")[2] for n in data["nodes"]]
    if "manualTrigger" not in kinds and "executeWorkflowTrigger" not in kinds:
        errors.append(f"{name}: needs a manual trigger")
    names = {n["name"] for n in data["nodes"]}
    for source, outputs in data["connections"].items():
        targets = {link["node"] for group in outputs["main"] for link in group or []}
        if missing := ({source} | targets) - names:
            errors.append(f"{name}: connections name missing nodes {sorted(missing)}")
    for node, kind in zip(data["nodes"], kinds, strict=True):
        where = f"{name}: node '{node['name']}'"
        params = node.get("parameters", {})
        if "credentials" in node or params.get("authentication", "none") != "none":
            errors.append(f"{where} refers to a credential")
        if "webhookId" in node:
            errors.append(f"{where} has a webhook id")
        if kind in BLOCKED_NODES:
            errors.append(f"{where} uses the blocked node type {kind}")
        headers = params.get("headerParameters", {}).get("parameters", [])
        for header in headers:
            sensitive = re.search(r"auth|cookie|api-?key|token|secret", header["name"], re.I)
            if sensitive and not str(header["value"]).startswith(("={{", "=Bearer {{", "demo-")):
                errors.append(f"{where} has a literal {header['name']} header")
        for text in strings(params):
            for host in re.findall(r"https?://([\w.-]+)", text):
                if host not in LAB_HOSTS and node["type"] != "n8n-nodes-base.stickyNote":
                    errors.append(f"{where} calls {host}, which is not a lab service")
    return errors


def check_files(folder: Path) -> list[str]:
    errors: list[str] = []
    for path in files(folder):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            errors.append(f"{name} is a symbolic link")
        if path.stat().st_size > 400_000:
            errors.append(f"{name} is larger than 400 KB")
        if path.suffix in {".png", ".pdf", ".parquet"}:
            continue
        text = path.read_text()
        if SECRET.search(text):
            errors.append(f"{name} looks like it contains a secret")
        for match in EMAIL.finditer(text):
            if not re.search(r"(\.example|\.invalid|\.test|example\.(com|org|net))$", match[0]):
                errors.append(f"{name} contains the address {match[0]}")
        if PLACEHOLDER.search(text):
            errors.append(f"{name} contains placeholder text")
        if path.suffix == ".py":
            errors.append(f"{name}: this track has no Python for learners")
        if path.suffix == ".json":
            json.loads(text)
        if path.parent.name == "workflow" and path.suffix == ".json":
            errors += check_workflow(path, name)
    return errors


def check_readme(lab: Lab, folder: Path) -> list[str]:
    text = (folder / "README.md").read_text()
    errors: list[str] = []
    if re.findall(r"^## (.+)$", text, flags=re.M) != HEADINGS:
        errors.append(f"README sections must be exactly, in order: {', '.join(HEADINGS)}")
    if "```mermaid" not in text:
        errors.append("README needs a mermaid architecture diagram")
    tasks = text.partition("## Experiments")[2].partition("\n## ")[0]
    if len(re.findall(r"^### ", tasks, flags=re.M)) < 4 or tasks.count("**Done when:**") < 4:
        errors.append("README needs at least four experiments, each with a '**Done when:**' line")
    for part in ("**Real:**", "**Simulated:**"):
        if part not in text:
            errors.append(f"README needs a {part} paragraph")
    if f"lab.sh stop {lab.id[:7]}" not in text:
        errors.append("README needs the cleanup command")
    for target in re.findall(r"\]\((?!https?://|#|mailto:)([^)#]+)", text):
        if not (folder / target).exists():
            errors.append(f"README links to a missing file: {target}")
    for fault in re.findall(r"lab\.sh break \S+ ([a-z0-9-]+)", text):
        if not (folder / "breaks" / fault).is_dir():
            errors.append(f"README names a missing fault: {fault}")
    return errors


def check_results(lab: Lab, folder: Path) -> list[str]:
    errors: list[str] = []
    expected = checks(folder / "expected/checks.csv")
    if len(expected) < 5 or set(expected.values()) != {"PASS"}:
        errors.append("expected/checks.csv needs at least five checks, all PASS")
    for outcome in lab.outcomes:
        if outcome.check not in expected:
            errors.append(f"outcome '{outcome.topic}' names an unknown check: {outcome.check}")
    faults = sorted(p for p in (folder / "breaks").glob("*") if p.is_dir())
    if len(faults) < 2:
        errors.append("needs at least two faults in breaks/")
    for fault in faults:
        must_fail = (fault / "must-fail.txt").read_text().splitlines()
        if not must_fail or not set(must_fail) <= set(expected):
            errors.append(f"{fault.name}/must-fail.txt must name existing checks")
        for path in files(fault):
            name = path.relative_to(fault)
            original = folder / name
            if original.exists() and original.read_bytes() == path.read_bytes():
                errors.append(f"{fault.name}/{name} is the same as the original")
    path = folder / "evidence.json"
    if not path.exists():
        return [*errors, f"no evidence; run: uv run python tools/low_code.py --run {lab.id[:7]}"]
    evidence = json.loads(path.read_text())
    if evidence["files_sha256"] != fingerprint(folder):
        errors.append("files changed since the last recorded run; run the lab again")
    if evidence["images"] != images(folder):
        errors.append("images changed since the last recorded run; run the lab again")
    if evidence["faults_caught"] != [f.name for f in faults]:
        errors.append("evidence does not cover every fault")
    return errors


def record(lab: Lab) -> bool:
    """Run the lab and every fault in Docker. Write evidence only if all of it worked."""
    folder = TRACK / lab.id
    for action in ("check", "break"):
        result = subprocess.run(["sh", str(TRACK / "lab.sh"), action, lab.id], timeout=900)
        if result.returncode:
            print(f"{lab.id}: `lab.sh {action}` failed, no evidence written")
            return False
    evidence = {
        "ran_on": dt.datetime.now(dt.UTC).date().isoformat(),
        "platform": f"{platform.system()} {platform.machine()}, Docker",
        "checks_passed": len(checks(folder / "expected/checks.csv")),
        "faults_caught": sorted(p.name for p in (folder / "breaks").iterdir() if p.is_dir()),
        "images": images(folder),
        "files_sha256": fingerprint(folder),
    }
    (folder / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return True


def week_titles() -> dict[int, tuple[str, str]]:
    projects = json.loads((ROOT / "catalog.json").read_text())["projects"]
    return {p["week"]: (p["phase"], p["week_title"]) for p in projects}


def catalog(labs: list[Lab]) -> str:
    weeks = week_titles()
    entries = []
    for lab in labs:
        folder = TRACK / lab.id
        evidence = json.loads((folder / "evidence.json").read_text())
        blob, tree = f"{REPOSITORY}/blob/main/low-code/{lab.id}", f"{REPOSITORY}/tree/main/low-code"
        workflows = sorted((folder / "workflow").glob("*.json"))
        entries.append(
            {
                "id": lab.id,
                "track": "low-code",
                "week": lab.week,
                "order": lab.order,
                "phase": weeks[lab.week][0],
                "week_title": weeks[lab.week][1],
                **lab.model_dump(include={"title", "summary", "difficulty", "hours", "concepts"}),
                "tools": lab.tools,
                "effort": lab.effort,
                "effort_label": EFFORT[lab.effort],
                "hosting": lab.hosting,
                "hosting_labels": [HOSTING[h] for h in lab.hosting],
                "tested": {k: evidence[k] for k in ("ran_on", "checks_passed", "faults_caught")},
                "not_run": lab.not_run,
                "guide_url": f"{blob}/README.md",
                "files_url": f"{tree}/{lab.id}",
                "workflow_urls": [f"{blob}/workflow/{p.name}" for p in workflows],
            }
        )
    data = {
        "version": 1,
        "track": "low-code",
        "repository": REPOSITORY,
        "coverage": {"weeks": sorted({lab.week for lab in labs}), "total_weeks": 40},
        "projects": entries,
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def index(labs: list[Lab]) -> str:
    covered = {lab.week for lab in labs}
    missing = [str(week) for week in range(1, 41) if week not in covered]
    flows = sum((TRACK / lab.id / "workflow").is_dir() for lab in labs)
    summary = (
        f"{len(labs)} labs for {len(covered)} of the 40 weeks. {flows} have a visual n8n flow."
    )
    if missing:
        summary += f" There is no lab yet for weeks {', '.join(missing[:-1])} and {missing[-1]}."
    lines = [
        START,
        "",
        summary,
        "",
        "| Week | Lab | Tools | You write | Runs on |",
        "| --- | --- | --- | --- | --- |",
    ]
    weeks = week_titles()
    for lab in labs:
        lines.append(
            f"| {lab.week} | [{lab.title}]({lab.id}/README.md)<br>{weeks[lab.week][1]} "
            f"| {', '.join(lab.tools)} | {EFFORT[lab.effort]} "
            f"| {'<br>'.join(HOSTING[h] for h in lab.hosting)} |"
        )
    return "\n".join([*lines, "", END])


def outputs(labs: list[Lab]) -> dict[Path, str]:
    readme = TRACK / "README.md"
    body = re.sub(f"{START}.*?{END}", lambda _: index(labs), readme.read_text(), flags=re.DOTALL)
    return {TRACK / "catalog.json": catalog(labs), readme: body}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--run", nargs="+", metavar="LAB", default=[])
    args = parser.parse_args()
    labs = load(args.run)
    chosen = labs if args.run else []
    if args.run and not chosen:
        print("no matching labs")
        return 1
    if not all([record(lab) for lab in chosen]):
        return 1
    failed = 0
    for lab in chosen or labs:
        folder = TRACK / lab.id
        errors = check_files(folder) + check_readme(lab, folder) + check_results(lab, folder)
        failed += bool(errors)
        print(f"{'FAIL' if errors else 'ok':4} {lab.id}")
        for error in errors:
            print("     " + error)
    if failed or args.run:
        return 1 if failed else 0
    release = Release.model_validate_json((TRACK / "release.json").read_text())
    weeks = sorted({x.week for x in labs})
    if weeks != release.weeks or len(labs) != release.labs:
        print(f"release.json names {release.labs} labs for weeks {release.weeks}")
        print(f"the folders hold {len(labs)} labs for weeks {weeks}")
        return 1
    stale = [p for p, text in outputs(labs).items() if not p.exists() or p.read_text() != text]
    if args.write:
        for path, text in outputs(labs).items():
            path.write_text(text)
    elif stale:
        print("stale generated files: " + ", ".join(p.name for p in stale))
        return 1
    print(f"{len(labs)} labs across {len(weeks)} of 40 weeks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
