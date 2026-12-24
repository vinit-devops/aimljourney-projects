"""Command line entry point. Run `uv run python -m w13_skills_a2a --help`."""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

import httpx

from .a2a import create_app
from .client import Client, RemoteError
from .selection import VAGUE, evaluate, load_requests
from .skills import ROOT, Session, SkillError, discover, everything_up_front
from .taxonomy import FIXES, classify, disagreements, load_runs

CSV = (ROOT / "fixtures/stock.csv").read_text()
COMMITS = (ROOT / "fixtures/commits.txt").read_text()


def show_disclosure() -> None:
    skills = discover()
    session = Session(skills)
    session.open("csv-health-check")
    session.run("csv-health-check", "scripts/check_csv.py", ["--key", "sku"], CSV)
    session.read("csv-health-check", "references/fixes.md")
    print("Progressive disclosure: one CSV request, estimated tokens")
    for what, cost in session.loaded:
        print(f"  {cost:>5}  {what}")
    print(f"  {session.total:>5}  total, against {everything_up_front(skills)} for every file")


def show_selection(vague: bool, threshold: int) -> None:
    labels = VAGUE if vague else {s.name: s.description for s in discover().values()}
    requests = load_requests()
    scores, wrong = evaluate(requests, labels, threshold)
    print(f"Skill selection: {len(requests) - len(wrong)} of {len(requests)} right")
    for score in scores:
        precision = "never opened" if score.precision is None else f"{score.precision:.0%}"
        print(f"  {score.skill:18}precision {precision:14}recall {score.recall:.0%}")
    for request, pick in wrong:
        print(
            f"  picked {pick or 'nothing':18}wanted {request.expected or 'nothing':18}"
            f"{request.text}"
        )


async def show_exchange(key: str) -> None:
    app = create_app(discover()["csv-health-check"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        tool = Client(http)
        await tool.call_tool(CSV, None)
        await tool.call_tool(CSV, key)
        remote = Client(http)
        url = await remote.card_url()
        task = await remote.send(url, "m-1", [CSV])
        question = task["status"]["message"]["parts"][0]["text"]
        remote.log[-1] += f": {question}"
        await remote.send(url, "m-2", [key], task["id"])
        done = await remote.wait(url, task["id"])
    print("The same check as an MCP-style tool")
    print("\n".join(f"  {line}" for line in tool.log))
    print("and as an A2A agent, over HTTP requests handled in this process")
    print("\n".join(f"  {line}" for line in remote.log))
    if "artifacts" in done:
        report = done["artifacts"][0]["parts"][0]["data"]
        print(
            f"  artifact: uneven lines {report['uneven_rows']}, "
            f"duplicates {report['duplicate_keys']}"
        )
    else:
        print(f"  {done['status']['message']['parts'][0]['text']}")


def show_failures() -> None:
    runs = load_runs()
    counts = Counter(classify(run) for run in runs if not run.correct)
    print(f"Failures in {len(runs)} invented runs, {sum(counts.values())} of them wrong")
    for failure, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])):
        print(f"  {count}  {failure:22}{FIXES.get(failure, '')}")
    for run, found in disagreements(runs):
        print(f"  {run.id}: the rules say '{found}', a person said '{run.label}'")


def run_skill(name: str, value: str, file: Path | None) -> None:
    skills = Session(discover())
    if name == "changelog-notes":
        script, flag, default = "scripts/group_commits.py", "--version", COMMITS
    else:
        script, flag, default = "scripts/check_csv.py", "--key", CSV
    print(skills.run(name, script, [flag, value], file.read_text() if file else default), end="")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w13_skills_a2a", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="disclosure, selection, both protocols and failures")
    choose = commands.add_parser("select", help="test skill selection with other settings")
    choose.add_argument("--vague", action="store_true", help="use poor descriptions")
    choose.add_argument("--threshold", type=int, default=2, help="shared words needed")
    run = commands.add_parser("run", help="run a skill's script on the sample or your own file")
    run.add_argument("skill", choices=sorted(discover()))
    run.add_argument("value", help="release version, or key column")
    run.add_argument("--file", type=Path)
    talk = commands.add_parser("exchange", help="run both protocol exchanges")
    talk.add_argument("--key", default="sku")
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "demo":
                show_disclosure()
                print()
                show_selection(vague=False, threshold=2)
                print()
                asyncio.run(show_exchange("sku"))
                print()
                show_failures()
            case "select":
                show_selection(args.vague, args.threshold)
            case "run":
                run_skill(args.skill, args.value, args.file)
            case _:
                asyncio.run(show_exchange(args.key))
    except (SkillError, RemoteError, OSError) as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
