import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w27_perf_lab import proofs
from w27_perf_lab.__main__ import main
from w27_perf_lab.budget import STAGES, Stage, bars, simulate
from w27_perf_lab.engine import Engine, Settings
from w27_perf_lab.hosting import Assumptions, break_even, monthly
from w27_perf_lab.load import arrivals, leave_early, percentile, run, sample_from
from w27_perf_lab.server import create_app, running

LIGHT = Settings(step_units=1, request_units=0, prefill_units=0, prepare_units=1)


async def read_all(engine: Engine, tokens: int) -> list[dict[str, str]]:
    return [json.loads(event) async for event in engine.stream(tokens)]


def test_blocking_work_moves_off_the_event_loop():
    assert proofs.loop_work(blocking=True) == (240, 0)
    assert proofs.loop_work(blocking=False) == (0, 240)


def test_repeating_the_text_grows_four_times_per_doubling():
    sizes = [200, 400, 800]
    before = proofs.growth(lambda n: proofs.bytes_streamed(True, n), sizes)
    after = proofs.growth(lambda n: proofs.bytes_streamed(False, n), sizes)
    assert all(factor > 3.8 for factor in before)
    assert all(1.9 < factor < 2.2 for factor in after)


def test_fix_lowers_measured_peak_memory():
    assert proofs.peak_memory(True, 1000) > 20 * proofs.peak_memory(False, 1000)


def test_both_event_formats_carry_the_same_text():
    async def texts(cumulative: bool) -> list[str]:
        engine = Engine(replace(LIGHT, cumulative=cumulative))
        return [e["text"] for e in await read_all(engine, 12)]

    parts, whole = asyncio.run(texts(False)), asyncio.run(texts(True))
    assert "".join(parts) == whole[-1]


def test_cancelled_task_does_not_mean_stopped_thread():
    assert proofs.steps_after_cancel(checks_flag=False) == (True, 200)
    assert proofs.steps_after_cancel(checks_flag=True) == (True, 5)


def test_leaving_a_stream_stops_its_tokens():
    async def leave(ignore: bool) -> dict[str, int]:
        engine = Engine(replace(LIGHT, ignore_cancel=ignore))
        stream = engine.stream(60)
        await anext(stream)
        await stream.aclose()  # type: ignore[attr-defined]
        for _ in range(20_000):  # bounded, so a bug fails here instead of hanging
            if not engine.active:
                break
            await asyncio.sleep(0.001)
        return engine.meter.counts()

    assert asyncio.run(leave(ignore=False))["tokens"] < 10
    wasteful = asyncio.run(leave(ignore=True))
    assert wasteful["tokens"] == 60
    assert wasteful["wasted_tokens"] >= 50


def test_requests_share_steps_when_batched():
    async def units(batch: int) -> int:
        engine = Engine(replace(LIGHT, prepare_units=0, max_batch=batch))
        await asyncio.gather(*(read_all(engine, 10) for _ in range(4)))
        assert engine.meter.tokens == 40
        return engine.meter.worker_units

    assert asyncio.run(units(1)) == 40
    assert asyncio.run(units(4)) <= 20


def test_app_streams_and_rejects_silly_sizes():
    async def go() -> tuple[httpx.Response, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=create_app(LIGHT))
        async with httpx.AsyncClient(transport=transport, base_url="http://test.example.com") as c:
            good = await c.post("/generate", params={"tokens": 3})
            return good, await c.post("/generate", params={"tokens": 0}), await c.get("/stats")

    good, bad, stats = asyncio.run(go())
    assert len(good.text.splitlines()) == 3
    assert bad.status_code == 422
    assert stats.json()["tokens"] == 3


def test_real_server_measures_load_and_notices_a_hang_up():
    with running("none") as url:
        result = asyncio.run(run(url, rate=50, count=4, tokens=3))
        assert len(result.samples) == 4
        assert all(0 < s.first <= s.total for s in result.samples)
        assert result.cpu_seconds > 0 and result.memory_mb > 1
        stats = asyncio.run(leave_early(url, tokens=400, read=2))
    assert stats["tokens"] < 12 + 200  # 12 from the load above, and far fewer than 400 more


def test_sample_counts_waiting_and_leaves_first_token_out_of_the_pace():
    sample = sample_from(due=10.0, stamps=[10.5, 10.6, 10.8])
    assert sample.first == pytest.approx(500)
    assert sample.per_token == pytest.approx(150)
    assert sample.total == pytest.approx(800)


@given(st.lists(st.integers(0, 1000), min_size=1), st.floats(0.01, 1))
def test_percentile_is_a_real_value_with_enough_below_it(values: list[int], share: float):
    result = percentile(values, share)
    assert result in values
    assert sum(v <= result for v in values) >= share * len(values) - 1e-6


def test_arrivals_are_repeatable_and_near_the_rate():
    times = arrivals(20, 2000, seed=1)
    assert times == arrivals(20, 2000, seed=1) == sorted(times)
    assert 2000 / times[-1] == pytest.approx(20, rel=0.1)


def test_p95_of_the_whole_is_below_the_sum_of_p95s():
    result = simulate(STAGES, 840, skip=False)
    assert result.p50 < result.p95 < result.sum_of_p95


def test_parallel_stages_cost_the_slowest_only():
    one = [Stage("a", 100, 100.001)]
    pair = [Stage("a", 100, 100.001, "g"), Stage("b", 60, 60.001, "g")]
    assert simulate(pair, 1, False).p50 == pytest.approx(simulate(one, 1, False).p50, abs=0.1)
    assert bars(pair)[1].index("#") == bars(pair)[0].index("#")


def test_skipping_optional_work_helps_only_the_tail():
    full, trimmed = simulate(STAGES, 840, False), simulate(STAGES, 840, True)
    assert trimmed.p95 < full.p95
    assert abs(trimmed.p50 - full.p50) < 5
    assert 0 < trimmed.skipped < 0.2


def test_break_even_is_the_first_volume_where_owning_wins():
    a = Assumptions()
    point = break_even(a)
    assert point is not None
    assert monthly(point, a).self_hosted < monthly(point, a).managed
    assert monthly(point - 1000, a).self_hosted >= monthly(point - 1000, a).managed
    assert break_even(replace(a, price_in=0, price_out=0), limit=1e6) is None


def test_quiet_service_still_pays_for_spare_gpus():
    bill = monthly(100, Assumptions())
    assert bill.gpus == 2
    assert bill.used < 0.01


def test_rates_must_be_positive():
    with pytest.raises(SystemExit):
        main(["measure", "--rates", "5,0"])
