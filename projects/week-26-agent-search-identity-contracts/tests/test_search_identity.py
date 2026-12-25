import asyncio
import base64
import json

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w26_search_identity.__main__ import INJECTION, main
from w26_search_identity.evaluate import evaluate, load_world
from w26_search_identity.identity import (
    AGENT_API,
    SEARCH_AUDIENCE,
    TENANT,
    made_up_id,
    obo_form,
)
from w26_search_identity.odata import (
    BadFilter,
    build_filter,
    compile_filter,
    naive_filter,
    quote,
)
from w26_search_identity.service import Index, create_app, embed
from w26_search_identity.tokens import Rejected, sign, user_groups, validate

WORLD = load_world()
PROVIDER = WORLD.provider
EXPECTED = PROVIDER.expected(AGENT_API)


def ask(user_token: str, text: str = "hotel", category: str | None = None):
    return asyncio.run(WORLD.agent().ask(user_token, text, category))


def post_search(token: str, body: dict[str, object]) -> httpx.Response:
    app = create_app(
        Index(WORLD.documents), "handbook", PROVIDER.expected(SEARCH_AUDIENCE), PROVIDER.now
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://x.example.com") as c:
            headers = {"Authorization": f"Bearer {token}"}
            return await c.post("/indexes/handbook/docs/search", headers=headers, json=body)

    return asyncio.run(send())


def search_token() -> str:
    form = obo_form(AGENT_API, WORLD.token("maya"))
    return str(PROVIDER.token_endpoint(form)["access_token"])


def test_token_for_another_service_is_rejected_despite_a_good_signature():
    token = PROVIDER.issue(SEARCH_AUDIENCE, "maya", scp="Docs.Ask")
    assert validate(token, PROVIDER.expected(SEARCH_AUDIENCE), PROVIDER.now)
    with pytest.raises(Rejected, match="wrong audience"):
        ask(token)
    assert post_search(WORLD.token("maya"), {"search": "hotel"}).status_code == 401


def test_changed_claims_break_the_signature():
    head, body, signature = WORLD.token("maya").split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    claims["groups"] = [made_up_id("hr")]
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    with pytest.raises(Rejected, match="bad signature"):
        ask(f"{head}.{forged}.{signature}")


def test_token_cannot_choose_its_own_algorithm():
    _, body, _ = WORLD.token("maya").split(".")
    none = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    with pytest.raises(Rejected, match="algorithm"):
        ask(f"{none}.{body}.")


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"iss": "https://login.example.com"}, "issuer"),
        ({"tid": made_up_id("other")}, "tenant"),
        ({"exp": PROVIDER.now - 301}, "expired"),
        ({"nbf": PROVIDER.now + 301}, "not valid yet"),
        ({"exp": None}, "validity"),
        ({"scp": "Docs.AskMore"}, "Docs.Ask"),
    ],
)
def test_wrong_claims_are_rejected(claims: dict[str, object], reason: str):
    with pytest.raises(Rejected, match=reason):
        ask(WORLD.token("maya", **claims))


def test_small_clock_differences_are_forgiven():
    assert ask(WORLD.token("maya", exp=PROVIDER.now - 200))


@given(st.text(max_size=60))
def test_garbage_tokens_are_rejected_not_crashed(text: str):
    with pytest.raises(Rejected):
        validate(text, EXPECTED, PROVIDER.now)


def test_scope_and_app_role_do_not_replace_each_other():
    agent = WORLD.agent()
    job = PROVIDER.issue(AGENT_API, "nightly", roles=["Index.Rebuild", "Docs.Ask"])
    assert agent.rebuild_index(job) == "rebuild queued"
    with pytest.raises(Rejected, match="delegated scope"):
        ask(job)
    with pytest.raises(Rejected, match="app role"):
        agent.rebuild_index(WORLD.token("maya", scp="Index.Rebuild"))


def test_on_behalf_of_keeps_the_user_and_changes_the_audience():
    claims = validate(search_token(), PROVIDER.expected(SEARCH_AUDIENCE), PROVIDER.now)
    assert claims["oid"] == made_up_id("maya")
    assert claims["azp"] == AGENT_API
    assert claims["tid"] == TENANT


def test_on_behalf_of_refuses_programs_and_other_services_tokens():
    job = PROVIDER.issue(AGENT_API, "nightly", roles=["Index.Rebuild"])
    with pytest.raises(Rejected, match="belongs to a program"):
        PROVIDER.token_endpoint(obo_form(AGENT_API, job))
    foreign = PROVIDER.issue(made_up_id("payroll-api"), "maya", scp="Pay.Read")
    with pytest.raises(Rejected, match="wrong audience"):
        PROVIDER.token_endpoint(obo_form(AGENT_API, foreign))


def test_injection_works_on_pasted_text_and_not_on_the_built_filter():
    def leaked(builder) -> list[str]:
        agent = WORLD.agent(make_filter=builder)
        hits = asyncio.run(agent.ask(WORLD.token("maya"), "salary dismissal", INJECTION))
        return [h.id for h in hits if not WORLD.may_read("maya", h.id)]

    assert leaked(naive_filter)
    assert leaked(build_filter) == []


@settings(max_examples=300)
@given(st.text(alphabet="ab' ()orne,qx", max_size=40))
def test_no_category_text_can_widen_the_filter(category: str):
    staff = [made_up_id("staff")]
    test = compile_filter(build_filter(staff, category))
    for document in WORLD.documents:
        expected = WORLD.may_read("maya", str(document["id"])) and document["category"] == category
        assert test(document) == expected


@given(st.text(max_size=30))
def test_quoting_survives_a_round_trip(value: str):
    assert compile_filter(f"name eq {quote(value)}")({"name": value})


def test_group_ids_must_be_guids_and_no_groups_means_no_results():
    with pytest.raises(ValueError):
        build_filter(["x') or (1 eq 1"], None)
    assert ask(WORLD.token("maya", groups=[])) == []


def test_missing_groups_in_a_large_token_fail_closed():
    with pytest.raises(Rejected, match="Microsoft Graph"):
        user_groups({"scp": "Docs.Ask", "_claim_names": {"groups": "src1"}})


def test_and_binds_tighter_than_or():
    test = compile_filter("a eq '1' and b eq '1' or c eq '1'")
    assert test({"a": "0", "b": "0", "c": "1"})
    assert not test({"a": "1", "b": "0", "c": "0"})
    with pytest.raises(BadFilter):
        compile_filter("a eq '1' b")


def test_request_and_response_follow_the_documented_shape():
    vector = {"kind": "vector", "vector": embed("hotel"), "fields": "content_vector", "k": 3}
    body = {"search": "hotel", "vectorQueries": [vector], "top": 2, "count": True}
    answer = post_search(search_token(), body).json()
    assert set(answer) == {"@odata.count", "value"}
    assert set(answer["value"][0]) == {"@search.score", "id", "title"}
    assert answer["value"][0]["id"] == "travel-1"
    assert answer["value"][0]["@search.score"] == pytest.approx(2 / 61)  # first in both lists
    assert post_search(search_token(), {"filter": "nonsense"}).status_code == 400
    assert post_search(search_token(), {"semantic": True}).status_code == 422


def test_approval_covers_exactly_what_was_shown_once():
    agent = WORLD.agent()
    boss = WORLD.token("lena", roles=["Share.Approve"])
    number = agent.propose(WORLD.token("maya"), "share_document", {"to": "a@example.com"})
    proposal = agent.proposals[number]
    with pytest.raises(Rejected, match="not approved"):
        agent.execute(number)
    with pytest.raises(Rejected, match="differs"):
        agent.approve(boss, number, "something else")
    agent.approve(boss, number, proposal.digest)
    proposal.arguments["to"] = "b@example.com"
    with pytest.raises(Rejected, match="changed after approval"):
        agent.execute(number)
    proposal.arguments["to"] = "a@example.com"
    agent.execute(number)
    with pytest.raises(Rejected, match="already done"):
        agent.execute(number)
    assert agent.shared == [{"to": "a@example.com"}]


def test_evaluation_has_misses_but_never_leaks():
    before, after = (asyncio.run(evaluate(WORLD, m)) for m in ("preFilter", "postFilter"))
    assert before.leaks == after.leaks == 0
    assert 0 < before.found < before.asked
    assert after.returned < before.returned


def test_foreign_signing_key_is_rejected():
    claims = validate(WORLD.token("maya"), EXPECTED, PROVIDER.now)
    with pytest.raises(Rejected, match="bad signature"):
        validate(sign(claims, b"some other key"), EXPECTED, PROVIDER.now)


def test_command_line_runs(capsys):
    assert main(["request", "--category", "it's"]) == 0
    assert "category eq 'it''s'" in capsys.readouterr().out
