"""Command line entry point. Run `uv run python -m w23_platform_slice --help`."""

import argparse
import asyncio
import copy
import json
import sys

from .compatibility import Json, breaking_changes
from .compose import assemble
from .contracts import ActionRun, AuditEvent
from .release import release_check
from .sdk import ApiError

SUPPORT, APPROVER, AUDITOR = "demo-ana", "demo-bo", "demo-cy"
CHANGES = ("optional-reply-field", "remove-reply-field", "new-required-field", "new-status")


def show_run(run: ActionRun) -> None:
    print(f"  {run.run_id}: {run.status}. {run.receipt or run.reason}")


def show_audit(events: list[AuditEvent]) -> None:
    for e in events:
        chain = " > ".join(f"{a.kind}:{a.id}" for a in e.actors)
        print(f"  {e.sequence} {e.action:16}{e.outcome:22}{chain}")


async def demo() -> None:
    assembly = assemble()
    ana, bo, cy = (assembly.client(t) for t in (SUPPORT, APPROVER, AUDITOR))
    print("Every line goes SDK > HTTP app > runtime. The model is a scripted stand-in.\n")
    print("1. Cited answers")
    for question in (
        "How many days do I have to return a lamp?",
        "How long is the warranty?",
        "Do you deliver on Sunday?",
    ):
        answer = await ana.ask(question)
        cited = ", ".join(f"{c.document_id} v{c.version}" for c in answer.citations) or "no source"
        print(f"  {question}\n    {answer.status}: {answer.text} [{cited}]")
    print("\n2. Actions with approval")
    show_run(await ana.request_action("Refund 20.00 for order 1001", "key-small-1"))
    waiting = await ana.request_action("Refund 120.00 for order 1002", "key-large-1")
    show_run(waiting)
    again = await ana.request_action("Refund 120.00 for order 1002", "key-large-1")
    print(f"  same key again: {again.run_id}, no second run")
    altered = waiting.model_copy(update={"proposal_hash": "0" * 64})
    for client, name, run in ((ana, "ana", waiting), (bo, "bo", altered)):
        try:
            await client.decide(run, "approve")
        except ApiError as exc:
            print(f"  {name} approves: {exc.status} {exc.problem.code}, {exc.problem.message}")
    show_run(await bo.decide(waiting, "approve"))
    show_run(await ana.request_action("Refund 30.00 for order 2001", "key-other-1"))
    print(f"  money moved: {assembly.store.refunds()}")
    print(f"\n3. Audit trail of {waiting.run_id}, read by the auditor")
    show_audit(await cy.audit(waiting.run_id))


def changed(spec: Json, change: str) -> Json:
    """Apply one invented contract change to a copy of the document."""
    spec = copy.deepcopy(spec)
    schemas = spec["components"]["schemas"]
    if change == "optional-reply-field":
        schemas["Answer"]["properties"]["language"] = {"type": "string"}
    elif change == "remove-reply-field":
        del schemas["Answer"]["properties"]["citations"]
    elif change == "new-required-field":
        schemas["AnswerRequest"]["properties"]["locale"] = {"type": "string"}
        schemas["AnswerRequest"]["required"].append("locale")
    else:
        schemas["ActionRun"]["properties"]["status"]["enum"].append("expired")
    return spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w23_platform_slice", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run both workflows through the SDK")
    release = commands.add_parser("release", help="run the release check")
    release.add_argument("--min-quality", type=float, default=0.8)
    contract = commands.add_parser("contract", help="see which contract changes break clients")
    contract.add_argument("--change", choices=CHANGES, nargs="+", default=list(CHANGES))
    commands.add_parser("openapi", help="print the current OpenAPI document")
    ask = commands.add_parser("ask", help="ask your own question")
    ask.add_argument("question")
    ask.add_argument("--token", default=SUPPORT)
    args = parser.parse_args(argv)

    if args.command == "demo":
        asyncio.run(demo())
    elif args.command == "release":
        checks = asyncio.run(release_check(args.min_quality))
        for check in checks:
            print(f"{'pass' if check.passed else 'FAIL'}  {check.name:20}{check.detail}")
        return 0 if all(check.passed for check in checks) else 1
    elif args.command == "contract":
        spec = assemble().app.openapi()
        for change in args.change:
            found = breaking_changes(spec, changed(spec, change))
            print(f"{change:22}{'BREAKING ' + '; '.join(found) if found else 'compatible'}")
    elif args.command == "openapi":
        print(json.dumps(assemble().app.openapi(), indent=2, sort_keys=True))
    else:
        try:
            answer = asyncio.run(assemble().client(args.token).ask(args.question))
        except ApiError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(answer.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
