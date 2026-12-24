import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w03_model_harness.__main__ import configurations, main
from w03_model_harness.adapters import (
    AsterAdapter,
    BirchAdapter,
    CedarAdapter,
    OllamaAdapter,
    fake_providers,
)
from w03_model_harness.capabilities import Claim, gaps, load_claims, probe_schema
from w03_model_harness.contracts import Request, load_tickets
from w03_model_harness.errors import POLICIES, ErrorClass, ProviderError, classify
from w03_model_harness.evaluate import compare, evaluate, paired_bootstrap
from w03_model_harness.fake_models import ASTER, BIRCH, CEDAR
from w03_model_harness.router import looks_easy, route
from w03_model_harness.runner import find_problems, triage

TICKETS = load_tickets()
GOOD = '{"category": "billing", "priority": "high", "order_id": "PW1234"}'


def solve(provider, text, request_id="x", **options):
    return asyncio.run(triage(provider, request_id, text, **options))


def score(name):
    return asyncio.run(evaluate(TICKETS, configurations()[name]))


def test_dataset_is_large_enough_and_covers_every_category():
    assert len(TICKETS) == 36 and len({t.id for t in TICKETS}) == 36
    assert {t.expected.category for t in TICKETS} == {
        "delivery", "billing", "account", "damage", "other",
    }  # fmt: skip
    for ticket in TICKETS:
        assert find_problems(ticket.expected.model_dump_json(), ticket.text)[1] == []


@pytest.mark.parametrize("name", ["aster", "birch", "cedar"])
@pytest.mark.parametrize("text", ["Where is PW1042?", "Naïve café `code`, no number"])
def test_streams_join_into_the_same_json_as_a_whole_reply(name, text):
    provider = fake_providers()[name]
    request = Request(request_id="s", text=text)

    async def both():
        pieces = [p async for p in provider.stream(request)]
        return pieces, (await provider.complete(request)).json_text

    pieces, whole = asyncio.run(both())
    assert len(pieces) > 3 and all(pieces)
    assert "".join(pieces) == whole


def test_wire_formats_really_differ():
    payload = {"text": "x", "problems": [], "metadata": {"request_id": "x", "attempt": 0}}
    bodies = [asyncio.run(s.send(payload)).body for s in (ASTER, BIRCH, CEDAR)]
    assert isinstance(bodies[0]["content"][0]["input"], dict)
    call = bodies[1]["choices"][0]["message"]["tool_calls"][0]
    assert isinstance(call["function"]["arguments"], str)
    assert "```json" in bodies[2]["message"]["content"]


@pytest.mark.parametrize(
    ("changed", "problem"),
    [
        ({"priority": "urgent"}, "priority: Input should be"),
        ({"order_id": "1234"}, "order_id: String should match"),
        ({"order_id": "PW9999"}, "PW9999 does not appear in the ticket"),
        ({"note": "hello"}, "note: Extra inputs"),
    ],
)
def test_contract_rejects_wrong_shape_and_invented_facts(changed, problem):
    text = json.dumps({**json.loads(GOOD), **changed})
    answer, problems = find_problems(text, "Refund PW1234 please")
    assert answer is None and problem in problems[0]


@given(st.text())
def test_arbitrary_output_never_crashes_the_checker(text):
    answer, problems = find_problems(text, "ticket")
    assert answer is None and problems


def test_one_repair_can_succeed():
    outcome = solve(BirchAdapter(), "I was charged twice today")
    assert outcome.repaired and outcome.calls == 2
    assert outcome.answer and outcome.answer.priority == "high"
    assert "priority" in outcome.rejections[0]


def test_repair_is_tried_once_then_the_failure_is_reported():
    outcome = solve(CedarAdapter(), "Do you offer guided tours?")
    assert outcome.answer is None and outcome.error is ErrorClass.INVALID_OUTPUT
    assert outcome.calls == 2


@pytest.mark.parametrize(
    ("status", "stop", "kind"),
    [
        (200, "tool_use", None),
        (200, "max_tokens", ErrorClass.TRUNCATED),
        (200, "refusal", ErrorClass.REFUSED),
        (400, None, ErrorClass.BAD_REQUEST),
        (401, None, ErrorClass.NOT_AUTHORIZED),
        (429, None, ErrorClass.RATE_LIMITED),
        (504, None, ErrorClass.TIMEOUT),
        (529, "refusal", ErrorClass.OVERLOADED),
        (418, None, ErrorClass.UNKNOWN),
    ],
)
def test_each_signal_gets_exactly_one_class(status, stop, kind):
    assert classify(status, stop) is kind


def test_every_error_class_has_a_policy():
    assert set(POLICIES) == set(ErrorClass)


@pytest.mark.parametrize(("status", "calls"), [(429, 3), (503, 3), (504, 2), (400, 1), (401, 1)])
def test_only_temporary_errors_are_retried(status, calls):
    faults = tuple(("x", attempt, status, "") for attempt in range(5))
    outcome = solve(AsterAdapter(replace(ASTER, faults=faults)), "Where is PW1042?")
    assert outcome.answer is None and outcome.calls == calls


def test_recovering_from_a_rate_limit_costs_time():
    faulty = AsterAdapter(replace(ASTER, faults=(("x", 0, 429, ""),)))
    outcome = solve(faulty, "Where is PW1042?")
    assert outcome.answer and outcome.calls == 2
    assert outcome.seconds > 0.5 + 0.7 * ASTER.seconds


def test_unknown_capability_fails_the_gate():
    assert gaps({"eu_region": Claim(None, "not documented")}, ["eu_region"]) == [
        "eu_region unverified (not documented)"
    ]
    assert gaps({}, ["streaming"])
    assert gaps(load_claims()["aster"], ["strict_schema", "eu_region"]) == []


def test_probe_contradicts_a_published_claim():
    assert load_claims()["birch"]["strict_schema"].value is True
    assert asyncio.run(probe_schema(BirchAdapter()))
    assert asyncio.run(probe_schema(AsterAdapter())) == []


def test_bootstrap_matches_a_known_interval():
    # 30 wins, 10 losses, 60 ties: mean 0.20, normal approximation 0.20 +/- 0.12.
    b = [1] * 30 + [0] * 10 + [1] * 60
    a = [0] * 30 + [1] * 10 + [1] * 60
    interval = paired_bootstrap(a, b)
    assert interval.mean == pytest.approx(0.20)
    assert interval.low == pytest.approx(0.08, abs=0.02)
    assert interval.high == pytest.approx(0.32, abs=0.02)


def test_pairing_removes_the_difference_between_easy_and_hard_cases():
    hard = [1.0, 9.0, 2.0, 30.0, 4.0]
    interval = paired_bootstrap(hard, [h + 0.5 for h in hard])
    assert interval.low == pytest.approx(0.5) and interval.high == pytest.approx(0.5)


def test_unpaired_runs_are_refused():
    run = configurations()["aster"]
    first, second = (asyncio.run(evaluate(TICKETS[i : i + 3], run)) for i in (0, 1))
    with pytest.raises(ValueError, match="not paired"):
        compare(first, second)


def test_careful_model_beats_the_small_one_and_costs_more():
    result = compare(score("cedar"), score("aster"))
    assert result["correct"].low > 0 and result["usd"].low > 0


def test_valid_output_can_still_be_wrong():
    wrong = [s for s in score("birch") if s.outcome.answer and not s.correct]
    assert len(wrong) > 5


def test_router_escalates_invalid_answers_but_not_wrong_ones():
    cedar, aster = CedarAdapter(), AsterAdapter()
    text = "Your driver was kind."
    assert looks_easy(text)
    escalated = asyncio.run(route(cedar, aster, "x", text))
    assert escalated.path == ["cedar", "aster"] and escalated.calls == 2
    kept = asyncio.run(route(cedar, aster, "x", "The driver scraped my gate, see PW1622."))
    assert kept.path == ["cedar"] and kept.answer and kept.answer.category == "delivery"


def test_a_refusal_is_never_sent_to_another_model():
    refusing = CedarAdapter(replace(CEDAR, faults=(("x", 0, 200, "refusal"),)))
    outcome = asyncio.run(route(refusing, AsterAdapter(), "x", "Where is parcel PW1042?"))
    assert outcome.path == ["cedar"] and outcome.error is ErrorClass.REFUSED


def test_ollama_adapter_against_a_mock_transport():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if body["stream"]:
            lines = [{"message": {"content": c}, "done": False} for c in (GOOD[:9], GOOD[9:])]
            lines.append({"message": {"content": ""}, "done": True})
            return httpx.Response(200, text="\n".join(map(json.dumps, lines)))
        reply = {
            "message": {"content": GOOD},
            "done_reason": "stop",
            "total_duration": 2_000_000_000,
        }
        return httpx.Response(200, json={**reply, "prompt_eval_count": 90, "eval_count": 30})

    async def go():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://ollama.test") as http:
            provider = OllamaAdapter("any-model", http)
            streamed = [p async for p in provider.stream(Request(request_id="x", text="t"))]
            return await triage(provider, "x", "Refund PW1234"), streamed

    outcome, streamed = asyncio.run(go())
    assert outcome.answer and outcome.seconds == 2 and outcome.usd == 0
    assert "".join(streamed) == GOOD
    assert seen[0]["format"]["additionalProperties"] is False


def test_ollama_errors_use_the_same_taxonomy():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async def go():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://ollama.test") as http:
            await OllamaAdapter("m", http).complete(Request(request_id="x", text="t"))

    with pytest.raises(ProviderError) as caught:
        asyncio.run(go())
    assert caught.value.kind is ErrorClass.OVERLOADED


def test_cli_shortlist(capsys):
    assert main(["shortlist", "--needs", "streaming,eu_region"]) == 0
    assert "birch  REJECT eu_region unverified" in capsys.readouterr().out
    assert main(["shortlist", "--needs", "telepathy"]) == 2
