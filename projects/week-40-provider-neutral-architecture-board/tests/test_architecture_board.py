import asyncio

import httpx
import pytest
from fastapi import HTTPException
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w40_architecture_board.__main__ import main
from w40_architecture_board.board import adr, assess, decide, judge, measure, owner_gaps
from w40_architecture_board.contracts import Claim, Design, Hearing, load_hearing
from w40_architecture_board.disaster import run_drill, worst_drill, worst_loss
from w40_architecture_board.economics import break_even, monthly_cents
from w40_architecture_board.issuer import CLIENT_ID, ISSUER, sign
from w40_architecture_board.probes import LOGIN_ATTACKS, World, probe_login, probe_tools

FIRST = load_hearing(1)
SECOND = load_hearing(2)


def finding(hearing: Hearing, option: str, control: str):
    result = assess(hearing, hearing.option(option))
    return next(f for f in result.findings if f.control == control)


def edited(hearing: Hearing, **changes) -> Hearing:
    return Hearing.model_validate(hearing.model_dump() | changes)


def test_first_hearing_approves_nothing():
    decision = decide(FIRST)
    assert decision.outcome == "not approved"
    assert decision.chosen is None
    assert "no option proved every control" in decision.reason


@pytest.mark.parametrize(
    ("option", "control", "code"),
    [
        ("one-provider", "region-rto", "weak"),
        ("one-provider", "region-rpo", "contradicted"),
        ("one-provider", "exit", "borrowed"),
        ("two-routes", "residency", "old"),
        ("own-hardware", "tools", "opinion"),
        ("own-hardware", "exit", "silent"),
    ],
)
def test_unsupported_claims_are_rejected_with_a_reason(option, control, code):
    result = finding(FIRST, option, control)
    assert (result.status, result.code) == ("unsupported", code)


def test_unseen_and_off_topic_evidence_is_rejected():
    option = FIRST.option("two-routes")
    evidence = measure(FIRST, option)
    control = next(c for c in FIRST.controls if c.id == "region-rto")
    unseen = Claim(control="region-rto", value=10, evidence="run:secret")
    other = Claim(control="region-rto", value=10, evidence="run:region-rpo")
    assert judge(unseen, control, "two-routes", evidence, FIRST).code == "unknown"
    assert judge(other, control, "two-routes", evidence, FIRST).code == "off-topic"


def test_honest_claim_that_misses_the_limit_is_not_called_unsupported():
    result = finding(SECOND, "own-hardware", "region-rto")
    assert (result.status, result.value) == ("missed", 87)


def test_second_hearing_approves_with_a_named_condition():
    decision = decide(SECOND)
    assert (decision.outcome, decision.chosen) == ("approved with conditions", "two-routes")
    chosen = next(o for o in decision.options if o.option == "two-routes")
    assert [c.who for c in chosen.conditions] == ["Ruth (data protection)"]
    assert chosen.conditions[0].by == "2031-04-17"


def test_cheapest_option_loses_when_it_misses_a_must_pass():
    decision = decide(SECOND)
    cheapest = min(decision.options, key=lambda o: o.base_cost_cents)
    assert cheapest.option == "one-provider" != decision.chosen
    assert cheapest.verdict == "not ready"


def test_two_accountable_people_block_the_approval():
    owners = [o.model_dump() for o in SECOND.owners]
    owners[-1]["accountable"] = ["Olga (on call)", "Ines (platform)"]
    hearing = edited(SECOND, owners=owners)
    assert decide(hearing).outcome == "not approved"
    assert owner_gaps(hearing) == ["emergency stop: 2 people are accountable, so nobody is"]
    assert "provider-rto: Build partner is external, with no end date" in owner_gaps(FIRST)
    assert len(owner_gaps(edited(SECOND, owners=[]))) == len(SECOND.controls) + 1


def test_questions_come_from_actual_gaps():
    decision = decide(SECOND)
    open_points = [f for o in decision.options for f in o.findings if f.status != "met"]
    text = "\n".join(decision.questions)
    assert all(f.detail in text for f in open_points)
    assert "login" not in text
    assert "3,200,000 requests" in text


def test_every_login_attack_is_stopped_and_honest_users_get_in():
    assert len(LOGIN_ATTACKS) == 9
    assert probe_login() == []


@pytest.mark.parametrize(
    ("skip", "attack"),
    [
        ("nonce", "token from another sign-in"),
        ("audience", "token for another app"),
        ("expiry", "expired token"),
    ],
)
def test_skipping_a_check_lets_its_attack_in(skip, attack):
    assert probe_login([skip]) == [attack]


def test_pkce_still_stops_a_forced_login_without_state():
    assert probe_login(["state"]) == []


def test_code_expires_and_works_once():
    async def scenario() -> tuple[int, int]:
        world = World(())
        async with world.browser() as ana:
            link = await world.to_code(ana, "ana")
            world.now += 61
            late = await ana.get(link)
            unknown = await ana.get((await ana.get("/login")).headers["location"] + "&user=nobody")
        assert isinstance(late, httpx.Response)
        return late.status_code, unknown.status_code

    assert asyncio.run(scenario()) == (400, 401)


def test_tool_limits_and_the_stop_button():
    assert probe_tools() == []


def test_small_quota_makes_the_second_route_useless():
    before, _ = worst_drill(FIRST.option("two-routes").design, "provider")
    after, _ = worst_drill(SECOND.option("two-routes").design, "provider")
    assert before.rto == 240
    assert after.rto == 6


def test_one_drill_can_flatter_the_backup():
    design = FIRST.option("one-provider").design
    lucky = run_drill(design, "region", 1440)
    assert lucky.rpo == 0
    assert worst_loss(design) == 1439


designs = st.builds(
    Design, regions=st.sampled_from([1, 2]), replication_minutes=st.integers(0, 30),
    backup_every_minutes=st.integers(1, 300), restore_minutes=st.integers(0, 300),
    model_routes=st.sampled_from([1, 2]), second_route_share=st.floats(0, 1),
    probe_every_minutes=st.integers(1, 10), failures_to_switch=st.integers(1, 5),
    switch_minutes=st.integers(0, 30),
)  # fmt: skip


@given(designs, st.sampled_from(["region", "provider"]), st.integers(300, 3000))
def test_recovery_never_beats_detection_or_outlasts_the_outage(design, failure, start):
    drill = run_drill(design, failure, start)
    detection = (design.failures_to_switch - 1) * design.probe_every_minutes
    assert min(240, detection + design.switch_minutes) <= drill.rto <= 240
    assert 0 <= drill.rpo <= max(design.replication_minutes, design.backup_every_minutes)


def test_servers_are_bought_whole():
    own = SECOND.option("own-hardware")
    full, one_more = (monthly_cents(SECOND, own, n) for n in (2_000_000, 2_000_001))
    assert one_more - full == own.prices.server_monthly
    assert break_even(SECOND, own, own) is None


def test_typo_in_a_hearing_is_refused():
    data = FIRST.model_dump()
    data["options"][0]["claims"][0]["evidnce"] = "run:login"
    with pytest.raises(ValidationError, match="evidnce"):
        Hearing.model_validate(data)
    data = FIRST.model_dump()
    data["options"][0]["claims"].append({"control": "login", "value": 0})
    with pytest.raises(ValidationError, match="repeated control"):
        Hearing.model_validate(data)


def test_record_keeps_rejected_options():
    text = adr(SECOND, decide(SECOND))
    assert "We choose two-routes" in text
    assert "## one-provider: not ready" in text
    assert "provider-rto: missed, 240 minutes, limit 10" in text


def test_command_line_exit_codes(capsys):
    assert main(["hearing", "--number", "1"]) == 1
    assert main(["identity", "--skip", "audience"]) == 1
    assert "GOT IN   token for another app" in capsys.readouterr().out
    assert main(["drill", "--second-route", "0.5", "--failure", "provider"]) == 0
    assert "carries only 50%" in capsys.readouterr().out


def test_another_spelling_of_the_same_signature_is_refused():
    world = World(())
    claims = {"iss": ISSUER, "aud": CLIENT_ID, "exp": world.now + 60, "nonce": "n"}
    refused = 0
    for number in range(50):  # Some of these signatures contain "-" or "_".
        token = sign(claims | {"sub": str(number)}, world.issuer.secret)
        assert world.portal.check(token, "n")["sub"] == str(number)
        with pytest.raises(HTTPException, match="signature"):
            world.portal.check(token + "!", "n")
        head, body, signature = token.split(".")
        other = signature.replace("-", "+").replace("_", "/")
        if other != signature:
            refused += 1
            with pytest.raises(HTTPException, match="signature"):
                world.portal.check(f"{head}.{body}.{other}", "n")
    assert refused
