import asyncio

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from hypothesis import given, settings
from hypothesis import strategies as st
from w20_serving_sim.__main__ import main
from w20_serving_sim.blocks import BlockAllocator
from w20_serving_sim.engine import simulate_continuous, simulate_static, static_batch_size
from w20_serving_sim.loopback import StubSettings, benchmark, make_stub, serve
from w20_serving_sim.metrics import (
    Timing,
    confidence_interval,
    percentile,
    summarise,
    summarise_run,
)
from w20_serving_sim.providers import cheapest, compare, load_catalogue
from w20_serving_sim.workload import Request, load_mix, load_profile, make_requests

PROFILE = load_profile()
MIX = load_mix()
REQUESTS = make_requests(MIX, 120, seed=3)


def with_blocks(blocks: int):
    return PROFILE.model_copy(update={"kv_blocks": blocks})


def summary_of(run):
    return summarise_run(run, MIX.targets, PROFILE.gpu_hour_price)


@pytest.mark.parametrize("clients", [4, 16, 48])
def test_continuous_batching_beats_static_at_every_level(clients):
    size = static_batch_size(PROFILE, MIX.max_prompt, MIX.max_output)
    static = summary_of(simulate_static(REQUESTS, PROFILE, clients, size))
    continuous = summary_of(simulate_continuous(REQUESTS, PROFILE, clients))
    assert continuous.tokens_per_second > static.tokens_per_second
    assert continuous.ttft_p95 < static.ttft_p95
    assert static.completed == continuous.completed == len(REQUESTS)


def test_first_token_time_of_one_request_can_be_checked_by_hand():
    run = simulate_continuous([Request(0, prompt=100, output=2)], PROFILE, 1)
    timing = Timing(0, run.finished[0].token_times)
    assert timing.ttft == pytest.approx((12 + 100 * 0.2) / 1000)
    assert timing.tpot == pytest.approx((12 + 0.4) / 1000)


def test_static_batch_makes_a_late_request_wait_for_the_longest_answer():
    requests = [Request(0, 10, 200), Request(1, 10, 5, arrival=0.01)]
    static = simulate_static(requests, PROFILE, None, batch_size=4)
    late = next(s for s in static.finished if s.request.id == 1)
    first = next(s for s in static.finished if s.request.id == 0)
    assert late.token_times[0] > first.token_times[-1]
    joined = simulate_continuous(requests, PROFILE, None)
    late = next(s for s in joined.finished if s.request.id == 1)
    assert late.token_times[0] < 0.1


def test_preempted_requests_still_finish_with_every_token():
    run = simulate_continuous(REQUESTS, with_blocks(400), 48)
    assert run.preemptions > 0
    assert any(s.preemptions for s in run.finished)
    assert len(run.finished) == len(REQUESTS)
    assert all(len(s.token_times) == s.request.output for s in run.finished)
    assert run.peak_blocks <= 400


def test_request_larger_than_the_cache_is_refused_and_the_rest_continue():
    requests = [Request(0, 5000, 10), Request(1, 50, 10)]
    run = simulate_continuous(requests, with_blocks(100), 1)
    assert [r.id for r in run.rejected] == [0]
    assert [s.request.id for s in run.finished] == [1]


def test_chunking_shortens_pauses_but_tiny_chunks_delay_first_tokens():
    whole, medium, tiny = (
        summary_of(simulate_continuous(REQUESTS, PROFILE, 16, chunk)) for chunk in (None, 256, 64)
    )
    assert medium.gap_p95 < whole.gap_p95 / 3
    assert tiny.gap_p95 < medium.gap_p95
    assert tiny.ttft_p95 > medium.ttft_p95


@settings(max_examples=60, deadline=None)
@given(
    sizes=st.lists(st.tuples(st.integers(1, 90), st.integers(1, 40)), min_size=1, max_size=12),
    blocks=st.integers(1, 20),
    clients=st.integers(1, 12),
    chunk=st.sampled_from([None, 1, 7, 64]),
)
def test_every_request_finishes_or_is_refused(sizes, blocks, clients, chunk):
    requests = [Request(i, prompt, output) for i, (prompt, output) in enumerate(sizes)]
    run = simulate_continuous(requests, with_blocks(blocks), clients, chunk)
    assert len(run.finished) + len(run.rejected) == len(requests)
    for sequence in run.finished:
        assert len(sequence.token_times) == sequence.request.output
        assert sequence.token_times == sorted(sequence.token_times)
        assert sequence.token_times[0] > sequence.issued


@given(st.lists(st.tuples(st.integers(0, 5), st.integers(0, 80), st.booleans()), max_size=40))
def test_blocks_are_never_shared_or_lost(actions):
    cache = BlockAllocator(total=12, block_tokens=8)
    for sequence, tokens, release in actions:
        before = cache.table(sequence)
        if release:
            assert cache.release(sequence) == len(before)
        elif cache.grow(sequence, tokens):
            assert cache.table(sequence)[: len(before)] == before
            assert len(cache.table(sequence)) >= cache.blocks_for(tokens)
        else:
            assert cache.table(sequence) == before
        owned = [block for s in range(6) for block in cache.table(s)]
        assert len(owned) == len(set(owned)) == cache.used


def test_cost_divides_the_whole_bill_by_good_requests_only():
    timings = [Timing(0, [0.1, 0.12]), Timing(0, [9.0, 9.02])]
    summary = summarise(timings, 0, seconds=3600, targets=MIX.targets, hour_price=2.0)
    assert summary.good == 1
    assert summary.cost_per_1000_good == pytest.approx(2000)
    none_good = summarise(timings[1:], 0, 3600, MIX.targets, 2.0)
    assert none_good.cost_per_1000_good is None


def test_percentile_returns_an_observed_value():
    assert percentile([1, 2, 3, 100], 0.5) == 2
    assert percentile([1, 2, 3, 100], 0.95) == 100


def test_interval_is_wider_with_fewer_runs():
    few = confidence_interval([1.0, 1.4, 1.2])[1]
    more = confidence_interval([1.0, 1.4, 1.2] * 3)[1]
    assert few > more > 0
    with pytest.raises(ValueError, match="between 2 and 10"):
        confidence_interval([1.0])


def test_hard_requirement_beats_price():
    options = load_catalogue()
    free_choice = cheapest(compare(options, REQUESTS, 100_000, 3.0))
    restricted = cheapest(compare(options, REQUESTS, 100_000, 3.0, data_must_stay=True))
    assert free_choice is not None and free_choice.option == "hosted API"
    assert restricted is not None and restricted.option == "managed endpoint"


def test_replicas_cover_the_peak():
    quotes = compare(load_catalogue(), REQUESTS, 864_000, good_per_second=3.0)
    # 10 per second on average, times the peak factor of 4, over 3 per GPU.
    assert quotes[1].replicas == 14


def test_benchmark_measures_a_real_stream_and_counts_refusals():
    async def scenario():
        async with serve(make_stub(StubSettings(token_seconds=0.02, max_active=2))) as url:
            quiet = await benchmark(url, concurrency=1, requests=3, tokens=4)
            crowded = await benchmark(url, concurrency=8, requests=16, tokens=4)
        return quiet, crowded

    quiet, crowded = asyncio.run(scenario())
    assert quiet.failures == {}
    assert all(len(t.token_times) == 4 and t.tpot >= 0.01 for t in quiet.timings)
    assert crowded.failures["HTTP 503"] > 0
    assert len(crowded.timings) + sum(crowded.failures.values()) == 16


def test_truncated_stream_is_a_failure_not_a_fast_answer():
    app = FastAPI()

    @app.post("/generate")
    async def generate():
        return StreamingResponse(iter(['data: {"token": "half"}\n\n']))

    async def scenario():
        async with serve(app) as url:
            return await benchmark(url, concurrency=2, requests=4, tokens=9)

    result = asyncio.run(scenario())
    assert result.timings == []
    assert result.failures == {"truncated stream": 4}


def test_cli_rejects_impossible_settings(capsys):
    assert main(["load", "--rate", "-1"]) == 2
    with pytest.raises(SystemExit):
        main(["load", "--clients", "0"])
    assert "at least 1" in capsys.readouterr().err
