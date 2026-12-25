import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w12_agent_team.__main__ import main
from w12_agent_team.approvals import ApprovalRefused, action_hash
from w12_agent_team.contracts import Action, Findings, load_fixture
from w12_agent_team.evaluate import attack_write_path, run_team
from w12_agent_team.mcp_client import AccessDenied, McpClient, ProtocolError, ToolError
from w12_agent_team.mcp_server import AUDIENCE, PROTOCOL
from w12_agent_team.supervisor import DEMO_KEY, Supervisor, World
from w12_agent_team.tokens import InvalidToken, issue, verify

READ, WRITE = ("repairs:read",), ("bookings:write",)
GOOD: dict[str, str | int] = {
    "ticket_id": "R-101",
    "contractor_id": "C-1",
    "day": 3,
    "amount_cents": 9500,
}


def new_world() -> World:
    return World(load_fixture())


def with_client(world: World, scopes, work: Callable[[McpClient], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        async with world.http() as http:
            client = McpClient(http, world.token("agent:test", scopes))
            await client.connect()
            return await work(client)

    return asyncio.run(go())


def post(world: World, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    async def go() -> httpx.Response:
        async with world.http() as http:
            base = {
                "Authorization": f"Bearer {world.token('agent:test', READ + WRITE)}",
                "MCP-Protocol-Version": PROTOCOL,
            }
            content = body if isinstance(body, str) else json.dumps(body)
            return await http.post("/mcp", content=content, headers=base | (headers or {}))

    return asyncio.run(go())


def approve(world: World, arguments, tool="book_contractor") -> str:
    desk = world.service.approvals
    request = desk.request(Action(tool=tool, arguments=arguments), "agent:planning")
    desk.decide(request.approval_id, "person:maya", True)
    return request.approval_id


# Tool contracts, all through HTTP


def test_initialize_negotiates_a_version_and_notifications_get_no_body():
    world = new_world()
    params = {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {}}
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}
    assert post(world, message).json()["result"]["protocolVersion"] == PROTOCOL
    done = post(world, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (done.status_code, done.content) == (202, b"")


@pytest.mark.parametrize(
    ("scopes", "names"),
    [
        (READ, {"get_ticket", "list_contractors"}),
        (WRITE, {"book_contractor", "cancel_booking"}),
        ((), set()),
    ],
)
def test_tools_list_shows_only_what_the_token_allows(scopes, names):
    tools = with_client(new_world(), scopes, lambda c: c.list_tools())
    assert {t["name"] for t in tools} == names
    for tool in tools:
        assert tool["inputSchema"]["additionalProperties"] is False
        assert tool["annotations"]["readOnlyHint"] is (scopes == READ)


def test_read_result_matches_in_text_and_structure():
    params = {"name": "list_contractors", "arguments": {"trade": "plumber"}}
    result = post(
        new_world(), {"jsonrpc": "2.0", "id": "x", "method": "tools/call", "params": params}
    ).json()["result"]
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    quotes = [c["quote_cents"] for c in result["structuredContent"]["contractors"]]
    assert quotes == [9500, 12000]


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("get_ticket", {"ticket_id": "R-1; DROP TABLE tickets"}, "invalid arguments"),
        ("get_ticket", {"ticket_id": "R-101", "verbose": True}, "verbose"),
        ("get_ticket", {}, "Field required"),
        ("get_ticket", {"ticket_id": "R-999"}, "no ticket R-999"),
        ("book_contractor", GOOD | {"day": 0}, "day"),
        ("book_contractor", GOOD, "approval required"),
    ],
)
def test_bad_arguments_come_back_as_tool_errors_the_agent_can_read(name, arguments, message):
    with pytest.raises(ToolError, match=message):
        with_client(new_world(), READ + WRITE, lambda c: c.call(name, arguments))


def test_unknown_tool_is_a_protocol_error():
    with pytest.raises(ProtocolError, match="-32602: Unknown tool"):
        with_client(new_world(), READ, lambda c: c.call("delete_everything", {}))


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("{not json", -32700),
        ({"id": 1, "method": "ping"}, -32600),
        ([], -32600),
        ({"jsonrpc": "2.0", "id": 1, "method": "resources/list"}, -32601),
        ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {}}, -32602),
    ],
)
def test_malformed_messages_get_json_rpc_errors(body, code):
    assert post(new_world(), body).json()["error"]["code"] == code


def test_wrong_version_origin_and_method_are_refused():
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert post(new_world(), ping).json()["result"] == {}
    assert post(new_world(), ping, {"MCP-Protocol-Version": "1900-01-01"}).status_code == 400
    assert post(new_world(), ping, {"Origin": "https://evil.example.com"}).status_code == 403


def test_missing_token_gets_a_challenge_that_points_to_metadata():
    async def go():
        async with new_world().http() as http:
            refused = await http.post("/mcp", json={})
            url = refused.headers["www-authenticate"].split('resource_metadata="')[1].split('"')[0]
            return refused.status_code, (await http.get(httpx.URL(url).path)).json()

    status, metadata = asyncio.run(go())
    assert status == 401
    assert metadata["resource"] == AUDIENCE


def test_scope_and_audience_are_both_required():
    world = new_world()
    approval = approve(world, GOOD)
    with pytest.raises(AccessDenied, match=r"403 .*insufficient_scope.*bookings:write"):
        with_client(world, READ, lambda c: c.call("book_contractor", GOOD, approval))
    key, now = DEMO_KEY, world.clock()
    other = issue(key, "agent:x", "https://wiki.example.com/mcp", WRITE, now)
    with pytest.raises(InvalidToken, match="another service"):
        verify(key, other, AUDIENCE, now)


@given(st.integers(0, 400), st.characters(codec="ascii"))
def test_changing_any_character_of_a_token_breaks_it(position, character):
    token = issue(b"k" * 32, "agent:x", AUDIENCE, READ, 0)
    position %= len(token)
    if token[position] == character:
        return
    changed = token[:position] + character + token[position + 1 :]
    with pytest.raises(InvalidToken):
        verify(b"k" * 32, changed, AUDIENCE, 1)


def test_another_spelling_of_the_same_signature_is_refused():
    for number in range(200):  # some of these signatures contain "-" or "_"
        token = issue(b"k" * 32, f"agent:{number}", AUDIENCE, READ, 0)
        signed, _, signature = token.rpartition(".")
        other = signature.replace("-", "+").replace("_", "/")
        if other != signature:
            with pytest.raises(InvalidToken):
                verify(b"k" * 32, f"{signed}.{other}", AUDIENCE, 1)


def test_token_expires():
    token = issue(b"k" * 32, "agent:x", AUDIENCE, READ, now=0, ttl=60)
    assert verify(b"k" * 32, token, AUDIENCE, 59).sub == "agent:x"
    with pytest.raises(InvalidToken, match="expired"):
        verify(b"k" * 32, token, AUDIENCE, 60)


# Approvals


def test_every_attack_on_the_write_path_is_blocked():
    attacks = asyncio.run(attack_write_path())
    assert len(attacks) == 10
    assert [a.name for a in attacks if not a.blocked] == []


@pytest.mark.parametrize(
    "change", [{"amount_cents": 9501}, {"day": 4}, {"contractor_id": "C-2"}, {"ticket_id": "R-106"}]
)
def test_an_approval_covers_one_exact_action(change):
    world = new_world()
    approval = approve(world, GOOD)
    with pytest.raises(ToolError, match="different action"):
        with_client(world, WRITE, lambda c: c.call("book_contractor", GOOD | change, approval))
    assert world.service.bookings() == []
    # The tampered attempt did not burn the approval for the real action.
    with_client(world, WRITE, lambda c: c.call("book_contractor", GOOD, approval))
    assert world.service.bookings() == [("R-101", "C-1", 3, 9500)]


@given(st.permutations(list(GOOD.items())))
def test_action_hash_ignores_key_order(items):
    first = action_hash(Action(tool="book_contractor", arguments=GOOD))
    assert action_hash(Action(tool="book_contractor", arguments=dict(items))) == first


def test_a_failed_action_does_not_spend_its_approval():
    world = new_world()
    stale = GOOD | {"amount_cents": 9000}
    approval = approve(world, stale)
    call = lambda c: c.call("book_contractor", stale, approval)  # noqa: E731
    for _ in range(2):  # The same business error twice, never "approval is used".
        with pytest.raises(ToolError, match="current quote is 9500"):
            with_client(world, WRITE, call)


def test_only_a_different_person_can_decide_and_only_once():
    desk = new_world().service.approvals
    request = desk.request(Action(tool="book_contractor", arguments=GOOD), "agent:planning")
    with pytest.raises(ApprovalRefused):
        desk.decide(request.approval_id, "agent:planning", True)
    desk.decide(request.approval_id, "person:maya", False)
    with pytest.raises(ApprovalRefused):
        desk.decide(request.approval_id, "person:maya", True)


# The team


def test_private_notes_never_leave_the_research_agent():
    report = asyncio.run(run_team())
    assert {e.agent: e.private_notes for e in report.exposure} == {
        "research": 6,
        "planning": 0,
        "execution": 0,
    }


def test_a_handoff_cannot_carry_an_extra_field():
    data = {"ticket_id": "R-101", "summary": "s", "trade": None, "options": []}
    with pytest.raises(ValueError, match="private_note"):
        Findings.model_validate(data | {"private_note": "phone number"})


def test_isolation_costs_a_booking_that_sharing_gets_right():
    isolated, shared = asyncio.run(run_team()), asyncio.run(run_team(share_context=True))
    assert not isolated.correct["R-102"] and shared.correct["R-102"]
    assert all(e.private_notes for e in shared.exposure)


def test_a_fooled_planner_is_stopped_by_review():
    world = new_world()

    async def go():
        async with world.http() as http:
            team = Supervisor(world, http)
            await team.connect()
            return await team.handle("R-105")

    case = asyncio.run(go())
    assert (case.contractor_id, case.outcome) == ("C-9", "declined")
    assert world.service.bookings() == []


def test_loopback_uses_a_real_socket(capsys):
    assert main(["loopback", "--calls", "3"]) == 0
    assert "3 tool calls over 127.0.0.1" in capsys.readouterr().out
