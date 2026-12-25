import asyncio
import json
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w33_control_plane import attacks, exchange, sdk, services, tokens
from w33_control_plane.__main__ import main
from w33_control_plane.attacks import ATTACKS, READ, REFUND, World, attack
from w33_control_plane.exchange import actors, attenuate
from w33_control_plane.sbom import installed, load, review
from w33_control_plane.sdk import InsecureAddress, ToolClient, ToolError, check_address
from w33_control_plane.threats import FIXTURES, load_model
from w33_control_plane.tokens import Denied, KeyRing, Secret

MODEL = load_model()
HIGH = [t for t in MODEL.threats if t.high]


def nothing(*_: object) -> None:
    return None


def trusting_verify(_ring, token: str, _audience: str, _now: float):
    return json.loads(tokens._decode(token.split(".")[1]))


REAL_CLIENT = httpx.AsyncClient


def following_client(**options):
    options["follow_redirects"] = True
    return REAL_CLIENT(**options)


# For each attack, the one defence to remove: where it lives, its name and a useless stand-in.
WEAKENED = {
    "forged_pass": (KeyRing, "verify", trusting_verify),
    "wrong_audience": (tokens, "check_audience", nothing),
    "changed_arguments": (services, "check_binding", nothing),
    "replayed_pass": (services.Gate, "spend", nothing),
    "expired_pass": (tokens, "check_time", nothing),
    "extra_scope": (exchange, "attenuate", lambda requested, *_: requested),
    "agent_beyond_policy": (exchange, "attenuate", lambda requested, *_: requested),
    "other_tenant": (services, "check_owner", lambda _, order: order),
    "passthrough": (tokens, "check_audience", nothing),
    "plain_http": (sdk, "check_address", lambda url: url),
    "double_refund": (sdk, "may_retry", lambda *_: True),
    "switched_off_agent": (exchange, "check_switch", nothing),
    "lookalike_package": (attacks, "review", lambda *_: []),
    "secret_in_error": (sdk, "_code", lambda reply: reply.text),
    "revoked_key": (KeyRing, "revoke", nothing),
    "untraceable_action": (exchange, "actors", lambda _: ()),
    "redirect": (sdk.httpx, "AsyncClient", following_client),
    "persuaded_agent": (exchange, "check_amount", nothing),
}


@pytest.mark.parametrize("threat", HIGH, ids=lambda t: t.id)
def test_every_high_risk_threat_is_stopped(threat):
    assert threat.attack is not None
    assert attack(threat.attack) is not None


@pytest.mark.parametrize("name", sorted(ATTACKS))
def test_each_attack_works_once_its_defence_is_removed(name: str, monkeypatch):
    """Without this, an attack that never worked would look like a perfect defence."""
    assert attack(name) is not None
    place, attribute, useless = WEAKENED[name]
    monkeypatch.setattr(place, attribute, useless)
    assert attack(name) is None


def test_model_has_no_gaps_and_notices_new_ones():
    names = set(ATTACKS)
    assert MODEL.gaps(names) == []
    assert any("T01 names a missing attack" in g for g in MODEL.gaps(names - {"forged_pass"}))
    fewer = MODEL.model_copy(update={"threats": [t for t in MODEL.threats if t.flow != "F3"]})
    assert fewer.gaps(names) == ["F3 crosses a boundary and has no threat"]
    untested = HIGH[0].model_copy(update={"attack": None})
    assert len(MODEL.model_copy(update={"threats": [*MODEL.threats, untested]}).gaps(names)) == 2


def test_allowed_refund_reaches_payments_with_a_new_pass():
    async def go() -> tuple[World, dict]:
        world = World()
        async with world.client() as client:
            return world, await client.call(*REFUND)

    world, result = asyncio.run(go())
    assert result["cents"] == 1000
    (sent,) = world.payments.state.seen
    claims = world.control.keys.verify(sent.split()[1], "payments", world.now)
    assert (claims["sub"], claims["tenant"]) == ("ana", "acme")
    assert actors(claims) == ("support-tools", "helper-agent")


@given(
    held=st.sets(st.sampled_from("abcd")),
    allowed=st.sets(st.sampled_from("abcd")),
    wanted=st.sampled_from("abcd"),
)
def test_exchange_never_widens_a_scope(held, allowed, wanted):
    try:
        granted = attenuate(wanted, " ".join(held), sorted(allowed))
    except Denied:
        assert wanted not in held & allowed
    else:
        assert granted == wanted and wanted in held & allowed


def test_pass_never_outlives_the_session_it_came_from():
    world = World()
    world.now += exchange.SESSION_SECONDS - 10
    world.agent = world.control.register("helper-agent")
    claims = world.control.keys.verify(world.ask(*READ).reveal(), "support-tools", world.now)
    assert claims["exp"] - world.now == 10


def test_user_session_cannot_pose_as_an_agent():
    world = World()
    with pytest.raises(Denied, match="invalid_client"):
        world.control.exchange(
            world.user, world.user, "support-tools", "orders:read", "read_order", {}
        )
    assert world.control.log[-1].allowed is False


@pytest.mark.parametrize("cents", ["50000", True, 1.5, None])
def test_odd_amounts_are_refused_before_any_comparison(cents):
    with pytest.raises(Denied, match="invalid_request"):
        World().ask("refund_order", {"order_id": "ORD-1", "cents": cents})


def test_rotation_keeps_old_tokens_until_the_overlap_ends():
    ring = KeyRing()
    ring.rotate(0, 100)
    claims = {"iss": tokens.ISSUER, "aud": "x", "exp": 10_000}
    old = ring.sign(claims)
    ring.rotate(50, 100)
    assert ring.verify(old, "x", 149) == claims
    with pytest.raises(Denied, match="retired key"):
        ring.verify(old, "x", 150)
    assert ring.verify(ring.sign(claims), "x", 150) == claims


@pytest.mark.parametrize(
    "token", ["", "a.b", "a.b.c", "....", "e30.e30.e30", "\u00e9.\u00e9.\u00e9"]
)
def test_malformed_tokens_are_refused_cleanly(token: str):
    ring = KeyRing()
    ring.rotate(0, 1)
    with pytest.raises(Denied):
        ring.verify(token, "x", 0)


def test_refused_calls_point_to_the_metadata_and_hide_the_detail():
    world = World()
    reply = asyncio.run(world.send("nonsense", *READ))
    assert reply.status_code == 401
    assert "oauth-protected-resource" in reply.headers["www-authenticate"]
    assert reply.json() == {"error": "invalid_token"}

    async def metadata() -> dict:
        async with httpx.AsyncClient(transport=world.support, base_url="https://x.test") as http:
            return (await http.get("/.well-known/oauth-protected-resource")).json()

    assert asyncio.run(metadata())["scopes_supported"] == ["orders:read", "refunds:write"]


@pytest.mark.parametrize(
    ("url", "fine"),
    [
        ("https://tools.example.com/", True),
        ("http://127.0.0.1:8000", True),
        ("http://[::1]:8000", True),
        ("http://localhost:8000", True),
        ("http://localhost.example.com", False),
        ("http://10.0.0.5", False),
        ("https://user:pw@tools.example.com", False),
        ("ftp://127.0.0.1", False),
        ("tools.example.com", False),
    ],
)
def test_address_must_be_https_or_this_machine(url: str, fine: bool):
    if fine:
        assert check_address(url) == url.rstrip("/")
    else:
        with pytest.raises(InsecureAddress):
            check_address(url)


def test_idempotency_key_makes_a_retry_safe():
    world, lost = World(), []

    class LosesFirstAnswer(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            reply = await world.support.handle_async_request(request)
            if not lost:
                lost.append(request)
                raise httpx.ReadTimeout("lost", request=request)
            return reply

    result = asyncio.run(world.client(LosesFirstAnswer()).call(*REFUND, idempotency_key="case-1"))
    assert result["refund"] == "acme/case-1"
    assert len(world.payments.state.seen) == 2
    assert len(world.payments.state.refunds) == 1


@pytest.mark.parametrize(("read_only", "expected"), [(True, 3), (False, 1)])
def test_busy_server_is_retried_only_when_safe(read_only: bool, expected: int):
    calls = []

    def busy(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers["authorization"])
        return httpx.Response(503, json={"error": "busy"})

    with pytest.raises(ToolError, match="503 busy"):
        asyncio.run(World().client(httpx.MockTransport(busy)).call(*READ, read_only=read_only))
    assert len(calls) == len(set(calls)) == expected  # and every try had its own pass


def test_secrets_do_not_print():
    secret = Secret("abc123")
    client = ToolClient("https://x.test", lambda *_: secret)
    assert "abc123" not in f"{secret} {secret!r} {[secret]} {client!r}"


def test_bill_of_materials_policy(tmp_path: Path):
    findings = review(load(FIXTURES / "sbom.json"), load(FIXTURES / "advisories.json"))
    assert {f.component for f in findings if f.blocks} == {"larch-htpp 0.0.3", "maple-json 1.1.0"}
    assert {f.component for f in findings if not f.blocks} == {
        "larch-htpp 0.0.3",
        "maple-xml 3.0.0",
    }
    real = {part["name"] for part in installed("httpx")["components"]}
    assert {"httpx", "httpcore", "idna"} <= real


def test_command_line(capsys):
    assert main(["threats", "--id", "t09"]) == 0
    assert "401 invalid_token" in capsys.readouterr().out
    assert main(["threats", "--id", "T99"]) == 1
    assert main(["refund", "--cents", "4001"]) == 0
    assert "422 invalid_amount" in capsys.readouterr().out
