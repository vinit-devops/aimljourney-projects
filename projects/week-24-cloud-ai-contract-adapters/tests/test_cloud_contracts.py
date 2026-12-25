import asyncio
import json
from functools import partial

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w24_cloud_contracts.__main__ import SCENARIOS, main
from w24_cloud_contracts.bedrock import BedrockModel, document_name
from w24_cloud_contracts.contracts import (
    Document,
    EmbedRequest,
    GenerateRequest,
    Message,
    ProviderError,
    SuppliedDocuments,
    Unsupported,
    kind_for_status,
    unit_length,
)
from w24_cloud_contracts.recordings import FIXTURES, PROVIDERS, connect
from w24_cloud_contracts.suite import (
    CHECKS,
    DOCUMENTS,
    QUESTION,
    SEARCH,
    grounded_request,
    run_suite,
)
from w24_cloud_contracts.vertex import VertexModel, _character


def answering(handler) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, base_url="https://cloud.example.com")


def vertex_with(handler, batch: int = 5) -> VertexModel:
    return VertexModel(answering(handler), "p", "eu", "chat-model", "embed-model", batch)


def grounded(provider: str):
    model = connect(provider, "grounded")
    return asyncio.run(model.generate(grounded_request(model)))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_adapter_passes_the_whole_contract_suite(provider):
    results = asyncio.run(run_suite(partial(connect, provider)))
    assert len(results) == len(CHECKS) == 13
    assert [r.name for r in results if not r.passed] == []


def test_suite_catches_an_adapter_that_forwards_byte_offsets(monkeypatch):
    monkeypatch.setattr("w24_cloud_contracts.vertex._character", lambda _part, offset: offset)
    results = asyncio.run(run_suite(partial(connect, "vertex")))
    assert [r.name for r in results if not r.passed] == ["citation offsets count characters"]


def test_suite_catches_an_adapter_that_returns_the_canned_refusal(monkeypatch):
    finishes = {"end_turn": "complete", "max_tokens": "length"}
    monkeypatch.setattr("w24_cloud_contracts.bedrock._FINISH", finishes)
    failed = {r.name for r in asyncio.run(run_suite(partial(connect, "bedrock"))) if not r.passed}
    assert failed == {
        "a blocked answer carries no text",
        "a blocked prompt is a result, not an error",
    }


def test_both_providers_use_the_same_scenarios():
    names = [set(json.loads((FIXTURES / f"{p}.json").read_text())) for p in PROVIDERS]
    assert names[0] == names[1] == set(SCENARIOS)


@given(st.text(max_size=30), st.integers(0, 30))
def test_byte_offsets_become_character_offsets(text, cut):
    prefix = text[:cut]
    assert _character(text, len(prefix.encode())) == len(prefix)


def test_same_question_becomes_two_different_bodies():
    request = GenerateRequest(
        messages=(
            Message(role="user", text="Hi"),
            Message(role="assistant", text="Hello"),
            Message(role="user", text="Bye"),
        ),
        system="Be brief.",
    )
    vertex, bedrock = (connect(p).body(request) for p in PROVIDERS)
    assert [c["role"] for c in vertex["contents"]] == ["user", "model", "user"]
    assert vertex["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert vertex["generationConfig"]["maxOutputTokens"] == 512
    assert [m["role"] for m in bedrock["messages"]] == ["user", "assistant", "user"]
    assert bedrock["system"] == [{"text": "Be brief."}]
    assert bedrock["inferenceConfig"]["maxTokens"] == 512


@pytest.mark.parametrize(("provider", "source"), [("vertex", DOCUMENTS), ("bedrock", SEARCH)])
def test_unsupported_grounding_sends_nothing(provider, source):
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500)

    model = vertex_with(handler) if provider == "vertex" else BedrockModel(answering(handler), "m")
    with pytest.raises(Unsupported):
        asyncio.run(model.generate(QUESTION.model_copy(update={"grounding": source})))
    assert sent == []


def test_citations_share_a_span_but_not_the_same_evidence():
    vertex, bedrock = grounded("vertex"), grounded("bedrock")
    a, b = vertex.citations[0], bedrock.citations[0]
    assert (a.start, a.end) == (b.start, b.end) == (9, 54)
    assert a.uri and a.quote is None
    assert b.quote and b.uri is None
    # The caller's title comes back even though Bedrock saw a cleaned-up name.
    assert b.title == "returns_policy.txt"


def test_every_dropped_detail_is_reported():
    assert {x.field for x in grounded("vertex").losses} == {
        "safety.severity",
        "citations.confidence",
    }
    assert {x.field for x in grounded("bedrock").losses} == {"citations.source_position"}


def test_unknown_content_block_is_a_loss_and_not_a_crash():
    body = {
        "output": {"message": {"content": [{"text": "Yes."}, {"toolUse": {"name": "x"}}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 1, "outputTokens": 1},
    }
    model = BedrockModel(answering(lambda _: httpx.Response(200, json=body)), "m")
    reply = asyncio.run(model.generate(QUESTION))
    assert reply.text == "Yes." and reply.losses[0].reason == "block skipped: toolUse"


def test_safety_ratings_depend_on_the_guardrail():
    with_one, without = (connect("bedrock", guardrail=g) for g in (True, False))
    assert "safety_ratings" in with_one.capabilities - without.capabilities
    assert "guardrailConfig" in with_one.body(QUESTION)
    assert "guardrailConfig" not in without.body(QUESTION)


@given(st.text(max_size=300), st.integers(1, 99))
def test_document_names_always_fit_the_documented_rules(title, number):
    name = document_name(title, number)
    assert 1 <= len(name) <= 200 and "  " not in name
    assert all(c.isascii() and (c.isalnum() or c in " -()[]") for c in name)


def test_model_identifiers_are_escaped_in_the_path():
    paths: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path)
        return httpx.Response(429, json={"message": "slow down"})

    with pytest.raises(ProviderError):
        asyncio.run(BedrockModel(answering(handler), "a.b-v1:0").generate(QUESTION))
    assert paths == [b"/model/a.b-v1%3A0/converse"]


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, "invalid"),
        (404, "not_found"),
        (408, "timeout"),
        (424, "unavailable"),
        (503, "unavailable"),
    ],
)
def test_status_codes_map_to_neutral_errors(status, kind):
    assert kind_for_status(status) == kind


@pytest.mark.parametrize(
    ("failure", "kind"), [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "unavailable")]
)
def test_transport_failures_can_be_retried(failure, kind):
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure("no luck", request=request)

    with pytest.raises(ProviderError) as caught:
        asyncio.run(vertex_with(handler).generate(QUESTION))
    assert caught.value.kind == kind and caught.value.retryable


def test_batches_reduce_calls_only_where_the_provider_allows_it():
    request = EmbedRequest(texts=tuple("abcdefg"), task="query")
    calls = [
        asyncio.run(m.embed(request)).calls
        for m in (connect("vertex", batch=3), connect("vertex", batch=1), connect("bedrock"))
    ]
    assert calls == [3, 7, 7]


def test_task_type_reaches_vertex_and_is_reported_lost_on_bedrock():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        vector = {"values": [3.0, 4.0], "statistics": {"token_count": 1}}
        return httpx.Response(200, json={"predictions": [{"embeddings": vector}]})

    request = EmbedRequest(texts=("a",), task="query")
    reply = asyncio.run(vertex_with(handler).embed(request))
    assert bodies[0]["instances"][0]["task_type"] == "RETRIEVAL_QUERY"
    assert reply.vectors[0] == pytest.approx((0.6, 0.8)) and reply.losses == ()
    assert asyncio.run(connect("bedrock").embed(request)).losses[0].field == "task"


def test_missing_vectors_are_an_error_and_not_a_shift():
    model = vertex_with(lambda _: httpx.Response(200, json={"predictions": []}))
    with pytest.raises(ProviderError, match="2 texts sent, 0 vectors"):
        asyncio.run(model.embed(EmbedRequest(texts=("a", "b"), task="document")))


def test_impossible_vector_requests_are_refused():
    with pytest.raises(Unsupported, match="300 dimensions"):
        asyncio.run(
            connect("bedrock").embed(EmbedRequest(texts=("a",), task="query", dimensions=300))
        )
    with pytest.raises(ValueError, match="all zeros"):
        unit_length([0.0, 0.0])


def test_two_documents_with_one_title_get_different_names():
    twin = Document(title="Policy", text="x")
    request = QUESTION.model_copy(update={"grounding": SuppliedDocuments(documents=(twin, twin))})
    content = connect("bedrock").body(request)["messages"][-1]["content"]
    assert [c["document"]["name"] for c in content[1:]] == ["1 Policy", "2 Policy"]


def test_cli_exit_codes(capsys):
    assert main(["suite"]) == 0
    assert "FAIL" not in capsys.readouterr().out
    assert main(["embed", "--dimensions", "300"]) == 2
    assert main(["translate", "vertex", "--scenario", "throttled"]) == 2
