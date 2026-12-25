import asyncio
import copy
import json
import sqlite3

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w23_platform_slice.__main__ import changed, main
from w23_platform_slice.compatibility import breaking_changes
from w23_platform_slice.compose import assemble
from w23_platform_slice.contracts import ActionRun
from w23_platform_slice.release import (
    ALLOWED,
    boundary_violations,
    evaluate,
    release_check,
    snapshot,
)
from w23_platform_slice.sdk import ApiError, PlatformClient

LARGE = "Refund 120.00 for order 1002"


def sdk_pair(**options):
    assembly = assemble(**options)
    return assembly, assembly.client("demo-ana"), assembly.client("demo-bo")


def failure(coroutine) -> ApiError:
    with pytest.raises(ApiError) as caught:
        asyncio.run(coroutine)
    return caught.value


def raw(assembly, method: str, path: str, **options) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=assembly.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as http:
            headers = {"Authorization": "Bearer demo-ana", **options.pop("headers", {})}
            return await http.request(method, path, headers=headers, **options)

    return asyncio.run(send())


# Contract tests: what a client may rely on.


def test_openapi_document_matches_the_snapshot():
    assert assemble().app.openapi() == snapshot()


def test_answer_cites_the_exact_sentence_and_version():
    _, ana, _ = sdk_pair()
    answer = asyncio.run(ana.ask("How many days do I have to return a lamp?"))
    assert answer.status == "answered" and answer.text == answer.citations[0].quote
    assert (answer.citations[0].document_id, answer.citations[0].version) == ("returns", 3)


def test_answer_without_a_source_is_refused():
    _, ana, _ = sdk_pair()
    answer = asyncio.run(ana.ask("How long is the warranty?"))
    assert answer.status == "refused" and answer.citations == []
    assert "ten years" not in answer.text


@pytest.mark.parametrize(
    ("token", "status", "code"),
    [("nobody", 401, "unauthenticated"), ("demo-cy", 403, "forbidden")],
)
def test_identity_and_role_failures_use_the_problem_shape(token, status, code):
    error = failure(assemble().client(token).ask("How long does delivery take?"))
    assert (error.status, error.problem.code) == (status, code)
    assert error.problem.request_id.startswith("req-")


@pytest.mark.parametrize("body", [{}, {"question": "x"}, {"question": "fine?", "admin": True}])
def test_invalid_requests_name_the_field_but_not_the_value(body):
    reply = raw(assemble(), "POST", "/v1/answers", json=body)
    assert reply.status_code == 422 and reply.json()["code"] == "invalid_request"
    assert reply.headers["X-Request-Id"] == reply.json()["request_id"]
    assert "True" not in reply.text


def test_actions_require_an_idempotency_key():
    reply = raw(assemble(), "POST", "/v1/actions", json={"instruction": LARGE})
    assert reply.status_code == 422 and "idempotency-key" in reply.json()["message"]


def test_sdk_ignores_reply_fields_added_later():
    def newer_server(request: httpx.Request) -> httpx.Response:
        body = {"run_id": "r", "status": "refused", "text": "", "citations": [], "language": "en"}
        return httpx.Response(200, json=body)

    client = PlatformClient(
        httpx.AsyncClient(transport=httpx.MockTransport(newer_server), base_url="http://api"), "t"
    )
    assert asyncio.run(client.ask("anything")).run_id == "r"


def test_sdk_survives_an_error_page_from_a_proxy():
    transport = httpx.MockTransport(lambda _: httpx.Response(502, text="<html>bad gateway</html>"))
    client = PlatformClient(httpx.AsyncClient(transport=transport, base_url="http://api"), "t")
    assert failure(client.ask("anything")).problem.code == "unknown"


def test_model_outage_falls_back_then_reports_503_after_retries():
    _, ana, _ = sdk_pair(main_model_up=False)
    assert asyncio.run(ana.ask("What does a repair cost?")).status == "answered"
    assembly, ana, _ = sdk_pair(main_model_up=False, backup_model_up=False)
    error = failure(ana.ask("What does a repair cost?"))
    assert (error.status, error.problem.request_id) == (503, "req-3")
    assert assembly.store.broken_audit_link() is None


def test_token_budget_belongs_to_one_tenant():
    assembly, ana, _ = sdk_pair(tokens_per_tenant=150)

    async def spend() -> ApiError:
        with pytest.raises(ApiError) as caught:
            for _ in range(5):
                await ana.ask("How many days do I have to return a lamp?")
        await assembly.client("demo-gil").ask("How many days for returns?")
        return caught.value

    assert asyncio.run(spend()).problem.code == "budget_exhausted"


# The approval workflow.


def test_small_refund_runs_and_large_refund_waits():
    assembly, ana, _ = sdk_pair()
    small = asyncio.run(ana.request_action("Refund 20.00 for order 1001"))
    large = asyncio.run(ana.request_action(LARGE))
    assert (small.status, large.status) == ("completed", "waiting_for_approval")
    assert assembly.store.refunds() == [("1001", 2000)]


def test_approval_needs_another_person_the_right_hash_and_works_once():
    assembly, ana, bo = sdk_pair()
    run = asyncio.run(ana.request_action(LARGE))
    assert failure(ana.decide(run, "approve")).problem.code == "forbidden"
    tampered = run.model_copy(update={"proposal_hash": "0" * 64})
    assert failure(bo.decide(tampered, "approve")).problem.code == "proposal_changed"
    assert failure(assembly.client("demo-gil").decide(run, "approve")).status == 404
    assert assembly.store.refunds() == []
    assert asyncio.run(bo.decide(run, "approve")).status == "completed"
    assert failure(bo.decide(run, "approve")).problem.code == "already_decided"
    assert assembly.store.refunds() == [("1002", 12000)]


def test_rejected_action_never_runs():
    assembly, ana, bo = sdk_pair()
    run = asyncio.run(ana.request_action(LARGE))
    assert asyncio.run(bo.decide(run, "reject")).status == "rejected"
    assert assembly.store.refunds() == []


@pytest.mark.parametrize(
    ("instruction", "reason"),
    [
        ("Refund 30.00 for order 2001", "order not found"),  # belongs to another tenant
        ("Refund 30.00 for order 9999", "order not found"),
        ("Refund 46.00 for order 1001", "larger than the payment"),
        ("Refund 600.00 for order 1003", "finance team"),
        ("Please help with order 1001", "could not find"),
    ],
)
def test_denied_actions_say_why(instruction, reason):
    assembly, ana, _ = sdk_pair()
    run = asyncio.run(ana.request_action(instruction))
    assert run.status == "denied" and reason in run.reason
    assert assembly.store.refunds() == []


def test_same_key_gives_one_run_even_when_sent_together():
    assembly, ana, _ = sdk_pair()

    async def together() -> list[ActionRun]:
        text = "Refund 20.00 for order 1001"
        return await asyncio.gather(*(ana.request_action(text, "key-12345") for _ in range(5)))

    assert len({run.run_id for run in asyncio.run(together())}) == 1
    assert len(assembly.store.refunds()) == 1
    error = failure(ana.request_action("Refund 21.00 for order 1001", "key-12345"))
    assert error.problem.code == "key_reused"


def test_refund_and_audit_event_succeed_or_fail_together(monkeypatch):
    assembly, ana, bo = sdk_pair()
    run = asyncio.run(ana.request_action(LARGE))
    original = assembly.store.record

    def fail_on_execute(*args):
        if args[4] == "action.execute":
            raise sqlite3.OperationalError("disk full")
        original(*args)

    monkeypatch.setattr(assembly.store, "record", fail_on_execute)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(bo.decide(run, "approve"))
    assert assembly.store.refunds() == []
    monkeypatch.undo()
    assert asyncio.run(bo.decide(run, "approve")).status == "completed"


# Audit.


def test_audit_names_person_agent_and_tool():
    assembly, ana, bo = sdk_pair()
    run = asyncio.run(ana.request_action(LARGE))
    asyncio.run(bo.decide(run, "approve"))
    events = asyncio.run(assembly.client("demo-cy").audit(run.run_id))
    chains = [[a.id for a in e.actors] for e in events]
    assert chains == [["ana", "support-agent"], ["bo"], ["ana", "support-agent", "refunds.create"]]
    assert len({e.request_id for e in events}) == 2
    assert failure(ana.audit(run.run_id)).problem.code == "forbidden"


@settings(max_examples=20, deadline=None)
@given(st.integers(1, 6), st.sampled_from(["edit", "delete"]))
def test_changing_any_earlier_audit_event_is_detected(sequence, how):
    assembly, ana, _ = sdk_pair()
    for _ in range(7):
        asyncio.run(ana.ask("What does a repair cost?"))
    db = assembly.store._db
    if how == "edit":
        db.execute(
            "UPDATE audit SET body = replace(body, 'answered', 'refused') WHERE sequence = ?",
            (sequence,),
        )
    else:
        db.execute("DELETE FROM audit WHERE sequence = ?", (sequence,))
    assert assembly.store.broken_audit_link() == sequence


# Architecture and release.


def test_modules_only_import_what_they_are_allowed_to():
    assert boundary_violations() == []


def test_boundary_check_sees_every_kind_of_import():
    clean = dict.fromkeys(ALLOWED, "")
    for source in (
        "from .store import SqliteStore",
        "from . import store",
        "import w23_platform_slice.store",
        "def later():\n    from w23_platform_slice.store import SqliteStore",
    ):
        assert boundary_violations({**clean, "runtime": source}) == ["runtime imports store"]


def test_contract_check_separates_breaking_from_safe_changes():
    spec = snapshot()
    assert breaking_changes(spec, changed(spec, "optional-reply-field")) == []
    for change in ("remove-reply-field", "new-required-field", "new-status"):
        assert breaking_changes(spec, changed(spec, change)), change
    removed = copy.deepcopy(spec)
    del removed["paths"]["/v1/answers"]
    assert breaking_changes(spec, removed) == ["POST /v1/answers: removed"]


def test_evaluation_passes_safety_and_admits_a_wrong_answer():
    results = asyncio.run(evaluate(assemble()))
    assert all(r.passed for r in results if r.kind == "safety")
    assert [r.id for r in results if not r.passed] == ["send-back"]


def test_release_check_blocks_when_quality_is_too_low(capsys):
    assert all(check.passed for check in asyncio.run(release_check()))
    assert main(["release", "--min-quality", "0.95"]) == 1
    assert "FAIL  answer quality" in capsys.readouterr().out


def test_cli_reports_api_errors(capsys):
    assert main(["ask", "How long does delivery take?", "--token", "nobody"]) == 1
    assert "401 unauthenticated" in capsys.readouterr().err
    assert main(["openapi"]) == 0
    assert json.loads(capsys.readouterr().out)["info"]["version"] == "1.0.0"
