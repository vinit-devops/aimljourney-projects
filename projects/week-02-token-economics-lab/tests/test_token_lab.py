import asyncio
from collections.abc import Awaitable, Callable

import httpx
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w02_token_lab.__main__ import main
from w02_token_lab.attention import KVCache, TinyTransformer, generate
from w02_token_lab.client import (
    DeadlineExceeded,
    FirstTokenTimeout,
    Limits,
    ModelClient,
    ModelError,
    Overloaded,
    RequestRefused,
    StreamBroken,
    StreamStalled,
    TooManyWaiting,
    surviving_tasks,
)
from w02_token_lab.economics import (
    PROFILES,
    Usage,
    build_prompts,
    cost_usd,
    count,
    measure,
    simulate_arrivals,
)
from w02_token_lab.sampling import draw, probabilities
from w02_token_lab.server import SCENARIOS, ServerLog, scripted_server
from w02_token_lab.tokenizer import train, train_on_corpus

TOKENIZER = train_on_corpus(300)
FAST = Limits(first_token_seconds=0.2, idle_seconds=0.2)


@given(st.text())
def test_any_text_survives_a_round_trip(text):
    assert TOKENIZER.decode(TOKENIZER.encode(text)) == text


def test_training_joins_the_most_common_pair_first():
    tokenizer = train("aab aab aab ab", 2)
    assert tokenizer.vocabulary[256:] == [b"ab", b"aab"]
    assert len(tokenizer.encode("aab")) == 1


def test_familiar_text_needs_fewer_tokens_than_unfamiliar_text():
    english, code = "the parcel was delayed", "PW7709-QX14/83-ZZKD-22"
    assert len(english) == len(code)
    assert len(TOKENIZER.encode(english)) * 2 < len(TOKENIZER.encode(code))


def test_cache_changes_the_work_but_not_the_answer():
    model = TinyTransformer()
    prompt = [5, 17, 260, 5, 99, 120]
    plain, cached = (generate(model, prompt, 12, use_cache=c) for c in (False, True))
    assert plain.tokens == cached.tokens
    for a, b in zip(plain.logits, cached.logits, strict=True):
        np.testing.assert_allclose(a, b, atol=1e-10)
    assert plain.prefill_multiplications == cached.prefill_multiplications
    assert cached.decode_multiplications * 5 < plain.decode_multiplications


def test_cache_size_grows_with_every_token():
    model, cache = TinyTransformer(), KVCache()
    model.forward([1, 2, 3], cache)
    model.forward([4], cache)
    # 2 (keys and values) x layers x tokens x width
    assert cache.length == 4 and cache.numbers_stored == 2 * 2 * 4 * 32


def test_later_tokens_cannot_change_earlier_attention():
    model = TinyTransformer()
    a, b = KVCache(), KVCache()
    model.forward([1, 2, 3, 4], a)
    model.forward([1, 2, 3, 200], b)
    np.testing.assert_allclose(a.keys[1][:, :3], b.keys[1][:, :3])
    assert not np.allclose(a.keys[1][:, 3], b.keys[1][:, 3])


def test_context_window_is_enforced():
    model = TinyTransformer(max_length=8)
    with pytest.raises(ValueError, match="do not fit"):
        generate(model, [1] * 6, 5, use_cache=True)


logit_lists = st.lists(st.floats(-20, 20), min_size=1, max_size=12)


@given(logit_lists, st.floats(0.05, 5), st.floats(0.01, 1))
def test_top_p_keeps_the_smallest_group_that_reaches_the_mass(logits, temperature, top_p):
    full = probabilities(logits, temperature, 1.0)
    kept = probabilities(logits, temperature, top_p)
    group = full[kept > 0]
    assert kept.sum() == pytest.approx(1)
    assert group.sum() >= top_p - 1e-9
    assert group.sum() - group.min() < top_p + 1e-9


def test_temperature_zero_is_greedy_and_a_seed_repeats_a_draw():
    names = ["a", "b", "c"]
    assert probabilities([1.0, 3.0, 2.0], 0, 0.1).tolist() == [0, 1, 0]
    p = probabilities([1.0, 3.0, 2.0], 1, 1)
    assert draw(names, p, 50, seed=4) == draw(names, p, 50, seed=4)
    assert draw(names, p, 50, seed=4) != draw(names, p, 50, seed=5)


def test_cost_prices_each_token_class_separately():
    swift = PROFILES[0]
    # 1,000 fresh at $0.50, 2,000 cached at $0.05 and 100 output at $2.00 per million.
    assert cost_usd(Usage(1000, 2000, 100), swift) == pytest.approx(0.0008)


def test_ttft_follows_uncached_input_while_streaming_speed_does_not():
    short, _, long = build_prompts()
    deep = PROFILES[1]
    runs = {}
    for name, prompt, cached in (("short", short, 0), ("cold", long, 0), ("warm", long, 1)):
        usage = count(prompt, TOKENIZER, 50, cached=bool(cached))
        runs[name] = measure(simulate_arrivals(usage, deep))
    assert runs["cold"].ttft > 4 * runs["warm"].ttft > 4 * runs["short"].ttft
    assert runs["cold"].per_output_token == pytest.approx(runs["short"].per_output_token)


def with_client(
    limits: Limits, body: Callable[[ModelClient, ServerLog], Awaitable[None]]
) -> ServerLog:
    """Run `body`, then fail if any task or server stream is still alive."""

    async def go() -> ServerLog:
        before = asyncio.all_tasks()
        async with scripted_server() as (url, log), httpx.AsyncClient(base_url=url) as http:
            client = ModelClient(http, limits)
            await body(client, log)
            async with asyncio.timeout(2):
                await log.idle.wait()
            assert not client.connections.locked() and client.waiting == 0
        assert not await surviving_tasks(before)
        return log

    return asyncio.run(go())


@pytest.mark.parametrize(
    ("path", "error", "pieces", "retryable"),
    [
        ("silent", FirstTokenTimeout, 0, True),
        ("stalls", StreamStalled, 3, False),
        ("drops", StreamBroken, 5, False),
        ("garbage", StreamBroken, 2, False),
        ("fails", StreamBroken, 4, False),
        ("overloaded", Overloaded, 0, True),
        ("refused", RequestRefused, 0, False),
    ],
)
def test_each_failure_has_a_name_and_keeps_the_text_received(path, error, pieces, retryable):
    received: list[str] = []

    async def body(client: ModelClient, log: ServerLog) -> None:
        with pytest.raises(error) as caught:
            async with client.stream(f"/{path}") as stream:
                async for text in stream:
                    received.append(text)
        assert caught.value.retryable is retryable

    with_client(FAST, body)
    assert len(received) == pieces


def test_leaving_early_stops_the_server():
    async def body(client: ModelClient, log: ServerLog) -> None:
        async with client.stream("/endless") as stream:
            async for _ in stream:
                break

    log = with_client(Limits(), body)
    assert log.abandoned == 1
    assert log.events_sent < 1000 < SCENARIOS["endless"].tokens


def test_leak_check_notices_a_reader_nobody_stopped():
    async def go() -> int:
        before = asyncio.all_tasks()
        forgotten = asyncio.create_task(asyncio.Event().wait())
        found = len(await surviving_tasks(before))
        forgotten.cancel()
        return found

    assert asyncio.run(go()) == 1


def test_cancelling_the_caller_closes_the_stream_and_is_not_swallowed():
    async def body(client: ModelClient, log: ServerLog) -> None:
        started = asyncio.Event()

        async def read() -> None:
            async with client.stream("/endless") as stream:
                async for _ in stream:
                    started.set()

        task = asyncio.create_task(read())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert with_client(Limits(), body).abandoned == 1


def test_total_deadline_covers_a_stream_that_never_goes_quiet():
    async def body(client: ModelClient, log: ServerLog) -> None:
        with pytest.raises(DeadlineExceeded):
            async with client.stream("/endless") as stream:
                async for _ in stream:
                    pass

    assert with_client(Limits(total_seconds=0.1), body).abandoned == 1


def test_an_error_in_the_callers_code_is_passed_through():
    async def body(client: ModelClient, log: ServerLog) -> None:
        with pytest.raises(ZeroDivisionError):
            async with client.stream("/endless"):
                _ = 1 / 0

    with_client(Limits(), body)


def test_slow_reader_is_not_mistaken_for_a_stalled_server():
    async def body(client: ModelClient, log: ServerLog) -> None:
        async with client.stream("/complete") as stream:
            await asyncio.sleep(0.1)  # Longer than the idle limit, with the buffer full.
            assert len([t async for t in stream]) == 12
        assert stream.peak_buffered == 2

    with_client(Limits(idle_seconds=0.05, buffer=2), body)


def test_backpressure_reaches_the_server():
    async def body(client: ModelClient, log: ServerLog) -> None:
        async with client.stream("/bulky") as stream:
            await anext(stream)
            previous = -1
            while previous != log.events_sent:
                previous = log.events_sent
                await asyncio.sleep(0.05)
            assert stream.peak_buffered <= 3
            assert log.events_sent < SCENARIOS["bulky"].tokens

    with_client(Limits(buffer=3), body)


def test_full_client_refuses_instead_of_queueing_forever():
    async def body(client: ModelClient, log: ServerLog) -> None:
        async def finish() -> int:
            async with client.stream("/complete") as stream:
                return len([t async for t in stream])

        results = await asyncio.gather(*(finish() for _ in range(6)), return_exceptions=True)
        assert results.count(12) == 3
        assert sum(isinstance(r, TooManyWaiting) for r in results) == 3
        assert log.peak_streams == 1

    with_client(Limits(concurrent=1, waiting=2), body)


def test_waiting_for_a_connection_spends_the_deadline():
    async def body(client: ModelClient, log: ServerLog) -> None:
        await client.connections.acquire()
        with pytest.raises(DeadlineExceeded):
            async with client.stream("/complete"):
                pytest.fail("no connection was free")
        client.connections.release()

    assert with_client(Limits(concurrent=1, total_seconds=0.05), body).peak_streams == 0


@settings(max_examples=15, deadline=None)
@given(st.sampled_from(sorted(set(SCENARIOS) - {"bulky"})), st.integers(1, 6), st.integers(1, 3))
def test_no_scenario_leaks_wherever_the_reader_stops(path, stop_after, buffer):
    async def body(client: ModelClient, log: ServerLog) -> None:
        try:
            async with client.stream(f"/{path}") as stream:
                seen = 0
                async for _ in stream:
                    seen += 1
                    if seen == stop_after:
                        break
        except ModelError:
            pass

    limits = Limits(first_token_seconds=0.03, idle_seconds=0.03, buffer=buffer)
    with_client(limits, body)


def test_cli_rejects_impossible_settings(capsys):
    assert main(["sample", "--top-p", "0"]) == 2
    assert main(["backpressure", "--buffer", "0"]) == 2
    assert "top_p must be above 0" in capsys.readouterr().err
