import asyncio
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w21_ai_gateway.__main__ import main
from w21_ai_gateway.breaker import Breaker
from w21_ai_gateway.contracts import ChatRequest, load_platform
from w21_ai_gateway.gateway import HOLD_SECONDS, Job
from w21_ai_gateway.lab import ManualClock, burst, lab
from w21_ai_gateway.ledger import Ledger

QUESTION = [{"role": "user", "content": "Can I return a lamp?"}]


def used(setup, tenant="northwind"):
    return setup.gateway.ledger.usage(tenant)


def in_lab(scenario, **options):
    async def run():
        async with lab(**options) as setup:
            await scenario(setup)

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["unavailable", "hang"])
def test_failure_before_output_falls_back_and_costs_one_answer(fault):
    async def scenario(setup):
        setup.script([fault])
        response = await setup.chat()
        assert response.status_code == 200
        assert "own model" in response.json()["text"]
        assert used(setup) == {"settled": response.json()["usage"]["cost_nanodollars"]}

    in_lab(scenario)


def test_rejected_content_is_not_shopped_around():
    async def scenario(setup):
        setup.script(["reject"])
        response = await setup.chat()
        assert response.status_code == 400
        assert setup.own.calls == 0
        assert sum(used(setup).values()) == 0

    in_lab(scenario)


def test_no_fallback_after_the_client_has_seen_output():
    async def scenario(setup):
        setup.script(["break"])
        response = await setup.chat(stream=True)
        assert response.status_code == 200
        assert response.text.count("event: piece") == 3
        assert response.text.rstrip().splitlines()[-2] == "event: error"
        assert setup.own.calls == 0
        # Three words were produced and will be billed.
        assert used(setup) == {"estimated": 5 * 400 + 3 * 1600}

    in_lab(scenario)


def test_buffered_request_restarts_and_pays_for_both_attempts():
    async def scenario(setup):
        setup.script(["break"])
        body = (await setup.chat()).json()
        assert body["text"].endswith("(own model)")
        assert body["text"].count("You can") == 1
        partial, full = 5 * 400 + 3 * 1600, 5 * 300 + 14 * 900
        assert body["usage"]["cost_nanodollars"] == partial + full

    in_lab(scenario)


def test_stream_that_fails_before_output_gets_a_real_error_status():
    async def scenario(setup):
        setup.script(["unavailable"], ["unavailable"])
        response = await setup.chat(stream=True)
        assert response.status_code == 503
        assert response.headers["retry-after"] == "30"
        assert sum(used(setup).values()) == 0

    in_lab(scenario)


def test_circuit_opens_skips_the_path_and_recovers_with_one_probe():
    async def scenario(setup):
        setup.script(["unavailable"] * 3)
        for _ in range(5):
            assert (await setup.chat()).status_code == 200
        assert setup.managed.calls == 3
        setup.clock.now += 31
        assert "own model" not in (await setup.chat()).json()["text"]
        assert setup.gateway.breakers["managed"].state == "closed"

    in_lab(scenario)


def test_half_open_breaker_lets_only_one_request_through():
    clock = ManualClock()
    breaker = Breaker(clock, threshold=1, cooldown=10)
    breaker.failure()
    assert not breaker.allow()
    clock.now += 10
    assert [breaker.allow() for _ in range(3)] == [True, False, False]
    breaker.abandon()
    assert breaker.allow()
    breaker.failure()
    assert breaker.state == "open"


def test_data_rule_wins_over_availability():
    async def scenario(setup):
        setup.script([], ["unavailable"])
        assert (await setup.chat("clinic")).status_code == 503
        assert setup.managed.calls == 0

    in_lab(scenario)


def test_client_that_hangs_up_is_charged_and_releases_the_rest():
    async def scenario(setup):
        gateway = setup.gateway
        request = ChatRequest.model_validate({"model": "support-chat", "messages": QUESTION})
        job = gateway.admit(gateway.platform.tenants[0], request, "k")
        assert isinstance(job, Job)
        assert used(setup)["held"] > 100_000
        events = gateway.events(job, live=True)
        await anext(events)
        await events.aclose()
        assert used(setup) == {"estimated": 5 * 400 + 1600}
        # The key is free again, so the client can retry.
        assert (await setup.chat(key="k")).status_code == 200

    in_lab(scenario)


def test_burst_overspends_without_reservations_and_not_with_them():
    naive = asyncio.run(burst(30, 200_000, 20, reserve=False))
    safe = asyncio.run(burst(30, 200_000, 20, reserve=True))
    assert naive.accepted == 30 and naive.spent > naive.budget
    assert 0 < safe.accepted < 30 and safe.spent <= safe.budget


def test_parallel_writers_never_reserve_more_than_the_budget(tmp_path):
    path = tmp_path / "shared.db"
    Ledger(path)

    def attempt(number):
        return Ledger(path).open(f"e{number}", "t", 30, 200, 9e9, None, "d")

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(40)))
    assert results.count("held") == 6
    assert Ledger(path).usage("t") == {"held": 180}


@settings(max_examples=40, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 60), st.integers(0, 100)), max_size=25))
def test_budget_holds_when_real_cost_stays_within_the_reservation(calls):

    with tempfile.TemporaryDirectory() as folder:
        ledger = Ledger(Path(folder) / "l.db")
        for number, (hold, percent) in enumerate(calls):
            before = sum(ledger.usage("t").values())
            opened = ledger.open(f"e{number}", "t", hold, 150, 9e9, None, "d")
            assert (opened == "held") == (before + hold <= 150)
            if opened == "held" and number % 3:
                ledger.settle(f"e{number}", hold * percent // 100)
            assert sum(ledger.usage("t").values()) <= 150


def test_reservation_of_a_killed_process_is_kept_as_unclear(tmp_path):
    path = tmp_path / "crash.db"
    script = (
        "import os, sys; from pathlib import Path; from w21_ai_gateway.ledger import Ledger;"
        "print(Ledger(Path(sys.argv[1])).open('e', 't', 70, 100, 50.0, 'k', 'd'), flush=True);"
        "os._exit(9)"
    )
    folder = Path(__file__).resolve().parent.parent
    dead = subprocess.run(
        [sys.executable, "-c", script, str(path)], cwd=folder, capture_output=True, text=True
    )
    assert (dead.returncode, dead.stdout.strip()) == (9, "held")
    ledger = Ledger(path)
    assert ledger.open("f", "t", 10, 100, 60.0, "k", "d") == "in_progress"
    assert ledger.sweep(now=49.0) == 0
    assert ledger.sweep(now=50.0) == 1
    assert ledger.usage("t") == {"unclear": 70}
    assert ledger.open("f", "t", 10, 100, 60.0, "k", "d") == "held"


def test_expired_reservations_are_swept_by_normal_traffic():
    async def scenario(setup):
        gateway = setup.gateway
        request = ChatRequest.model_validate({"model": "support-chat", "messages": QUESTION})
        gateway.admit(gateway.platform.tenants[0], request, None)
        setup.clock.now += HOLD_SECONDS
        await setup.chat()
        assert set(used(setup)) == {"unclear", "settled"}

    in_lab(scenario)


def test_cache_never_crosses_tenants():
    async def scenario(setup):
        first = await setup.chat("northwind", allow_cache=True)
        again = await setup.chat("northwind", allow_cache=True)
        other = await setup.chat("clinic", allow_cache=True)
        assert [r.json()["served_from"] for r in (first, again, other)] == [
            "model",
            "cache",
            "model",
        ]
        assert again.json()["usage"]["cost_nanodollars"] == 0
        setup.clock.now += 601
        assert (await setup.chat(allow_cache=True)).json()["served_from"] == "model"

    in_lab(scenario)


def test_idempotency_key_replays_conflicts_and_stays_inside_the_tenant():
    async def scenario(setup):
        first = await setup.chat(key="k")
        again = await setup.chat(key="k")
        assert again.json()["id"] == first.json()["id"]
        assert setup.managed.calls == 1
        assert (await setup.chat(key="k", max_output_tokens=9)).status_code == 422
        assert (await setup.chat("clinic", key="k")).json()["served_from"] == "model"

    in_lab(scenario)


def test_same_key_at_the_same_time_calls_the_model_once():
    async def scenario(setup):
        setup.managed.gate = asyncio.Event()
        setup.gateway.idle_timeout = 30
        slow = asyncio.create_task(setup.chat(key="k"))
        while setup.managed.calls == 0:  # noqa: ASYNC110
            await asyncio.sleep(0)
        assert (await setup.chat(key="k")).status_code == 409
        setup.managed.gate.set()
        assert (await slow).status_code == 200
        assert setup.managed.calls == 1

    in_lab(scenario)


def test_rate_limit_refills_with_time_and_is_per_tenant():
    async def scenario(setup):
        codes = [(await setup.chat("clinic")).status_code for _ in range(6)]
        assert codes == [200] * 5 + [429]
        assert (await setup.chat("northwind")).status_code == 200
        setup.clock.now += 1
        assert (await setup.chat("clinic")).status_code == 200

    in_lab(scenario)


def test_contract_errors_do_not_leak():
    async def scenario(setup):
        wrong_key = await setup.client.get("/v1/catalog", headers={"Authorization": "Bearer x"})
        assert wrong_key.status_code == 401
        bad = await setup.chat(temprature=1, messages=[{"role": "user", "content": ""}])
        assert bad.status_code == 422
        assert "body.temprature" in bad.json()["error"]["message"]
        hidden = await setup.chat("clinic", model="contract-summary")
        missing = await setup.chat("clinic", model="contract-summarx")
        assert hidden.status_code == missing.status_code == 404
        assert (await setup.chat(max_output_tokens=401)).json()["error"]["code"] == "output_limit"

    in_lab(scenario)


def test_catalog_shows_allowed_services_without_provider_details():
    async def scenario(setup):
        platform = load_platform()
        for tenant in platform.tenants:
            headers = {"Authorization": f"Bearer {tenant.api_key}"}
            response = await setup.client.get("/v1/catalog", headers=headers)
            assert [s["alias"] for s in response.json()["services"]] == sorted(
                tenant.aliases, reverse=True
            )
            assert not any(p.name in response.text for p in platform.paths)

    in_lab(scenario)


def test_cli_burst_and_unknown_tenant(capsys):
    assert main(["burst", "--requests", "5", "--max-tokens", "10"]) == 0
    assert "within budget" in capsys.readouterr().out
    assert main(["catalog", "--tenant", "nobody"]) == 1
