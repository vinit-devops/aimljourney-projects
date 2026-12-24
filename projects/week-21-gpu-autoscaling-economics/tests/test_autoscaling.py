import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError
from w21_autoscaling.__main__ import main
from w21_autoscaling.assumptions import Assumptions, load_assumptions
from w21_autoscaling.economics import break_even, managed_cost_per_1000_good, monthly_own
from w21_autoscaling.fleet import MIXED_SPOT, ON_DEMAND, SHARED
from w21_autoscaling.scaler import Load, Scaler
from w21_autoscaling.simulate import simulate
from w21_autoscaling.traffic import DURATION, Request, make_traffic

DATA = load_assumptions()
MEDIUM = make_traffic(1.0, seed=5)


def with_replica(**changes) -> Assumptions:
    return DATA.model_copy(update={"replica": DATA.replica.model_copy(update=changes)})


def counted(result):
    return result.good + result.slow + result.gave_up + result.cut_off


def tokens_load(value: float) -> Load:
    return Load(ready=1, cpu=0, waiting=0, tokens=value)


def test_token_signal_reacts_where_the_processor_signal_sleeps():
    cpu, queue, tokens = (
        simulate(MEDIUM, DATA, signal=s, minimum_gpus=2) for s in ("cpu", "queue", "tokens")
    )
    assert cpu.peak_replicas == 2  # it never asked for more, although users were giving up
    assert cpu.gave_up > 100
    assert tokens.success > queue.success > cpu.success


def test_scaler_follows_the_kubernetes_formula():
    scaler = Scaler("tokens", target=10, minimum=1, maximum=20)
    assert scaler.desired(0, 3, tokens_load(48)) == 5
    # Within 10% of the target nothing changes, although rounding up would add a replica.
    assert Scaler("tokens", 10, 1, 20).desired(0, 3, tokens_load(32)) == 3
    assert Scaler("tokens", 10, 1, 20).desired(0, 3, tokens_load(900)) == 20
    assert Scaler("tokens", 10, 2, 20).desired(0, 3, tokens_load(0)) == 2


def test_scaling_down_waits_for_the_hold_time():
    scaler = Scaler("tokens", target=10, minimum=1, maximum=20, hold_down_seconds=300)
    assert scaler.desired(0, 2, tokens_load(80)) == 8
    assert scaler.desired(100, 8, tokens_load(20)) == 8
    assert scaler.desired(301, 8, tokens_load(20)) == 2


def test_longer_cold_start_loses_more_users():
    results = [
        simulate(MEDIUM, with_replica(cold_start_seconds=s), minimum_gpus=2) for s in (0, 240, 600)
    ]
    assert [r.success for r in results] == sorted((r.success for r in results), reverse=True)
    assert results[0].success > 0.99 > results[2].success


def test_more_reserve_buys_success_with_money():
    small = simulate(MEDIUM, DATA, minimum_gpus=1)
    large = simulate(MEDIUM, DATA, minimum_gpus=4)
    assert large.success > small.success
    assert large.gpu_cost > small.gpu_cost


def test_idle_fleet_costs_the_minimum_for_the_whole_time():
    result = simulate([], DATA, minimum_gpus=2)
    assert result.gpu_cost == pytest.approx(2 * 2.5 * 3)
    assert result.cost_per_1000_good is None


def test_spot_is_cheaper_and_frequent_interruptions_hurt():
    base = simulate(MEDIUM, DATA, minimum_gpus=4)
    calm, rough = (
        simulate(
            MEDIUM,
            DATA,
            strategy=MIXED_SPOT.model_copy(update={"interruptions_per_hour": rate}),
            minimum_gpus=4,
        )
        for rate in (0.0, 20.0)
    )
    assert calm.gpu_cost < base.gpu_cost
    assert calm.interruptions == 0 < rough.interruptions
    assert rough.success < calm.success


def test_answers_longer_than_the_notice_are_cut_off():
    slow = with_replica(fastest_request_per_second=1)
    strategy = MIXED_SPOT.model_copy(update={"interruptions_per_hour": 20.0})
    traffic = [Request(float(t), 100, 300) for t in range(0, 3600, 20)]
    result = simulate(traffic, slow, strategy=strategy, minimum_gpus=4)
    assert result.cut_off > 0
    assert counted(result) == len(traffic)


def test_shared_gpu_halves_the_smallest_step_and_refuses_large_requests():
    assert simulate([], DATA, strategy=SHARED, minimum_gpus=1).peak_replicas == 2
    big = [Request(0.0, 15_000, 100)]
    assert simulate(big, DATA, strategy=ON_DEMAND).good == 1
    with pytest.raises(ValueError, match="12000 tokens of one replica"):
        simulate(big, DATA, strategy=SHARED)


@hypothesis_settings(max_examples=15, deadline=None)
@given(
    rate=st.floats(0.02, 0.6),
    seed=st.integers(0, 1000),
    signal=st.sampled_from(["cpu", "queue", "tokens"]),
    strategy=st.sampled_from([ON_DEMAND, MIXED_SPOT, SHARED]),
    maximum=st.integers(1, 6),
)
def test_every_request_has_exactly_one_outcome(rate, seed, signal, strategy, maximum):
    traffic = make_traffic(rate, seed)
    result = simulate(
        traffic, DATA, signal=signal, strategy=strategy, maximum_gpus=maximum, seed=seed
    )
    assert counted(result) == len(traffic)
    assert result.gpu_cost > 0


def test_traffic_has_the_requested_average_and_a_rush():
    traffic = make_traffic(2.0, seed=9)
    assert len(traffic) / DURATION == pytest.approx(2.0, rel=0.05)
    rush = sum(3600 <= r.arrival < 7200 for r in traffic)
    assert rush > 1.5 * len(traffic) / 3


def test_managed_price_is_spread_over_good_answers_only():
    traffic = [Request(0, 1000, 500)] * 10
    # 1,000 x 0.6 + 500 x 2.4 = 1,800 millionths of a dollar per call.
    assert managed_cost_per_1000_good(traffic, DATA.prices) == pytest.approx(1.8 / 0.995)


@given(st.floats(0.5, 5), st.floats(0.1, 5), st.integers(1, 8))
def test_bills_cross_at_the_break_even_volume(managed, own, floor):
    result = break_even(managed, own, floor, DATA.prices)
    if own >= managed:
        assert result.monthly_requests is None
        return
    volume = result.monthly_requests
    assert volume is not None
    bill = monthly_own(volume, own, floor, DATA.prices)
    assert bill == pytest.approx(volume / 1000 * managed)
    assert monthly_own(volume * 0.9, own, floor, DATA.prices) > volume * 0.9 / 1000 * managed


def test_settings_are_validated():
    with pytest.raises(ValidationError):
        DATA.replica.model_validate({**DATA.replica.model_dump(), "gpus": 2})
    with pytest.raises(ValueError, match="minimum"):
        Scaler("cpu", 0.7, minimum=5, maximum=2)
    with pytest.raises(ValueError, match="above zero"):
        make_traffic(0, seed=1)


def test_cli_explains_unreliable_and_impossible_choices(capsys):
    assert main(["breakeven", "--level", "high"]) == 0
    assert "not comparable, only 94.8%" in capsys.readouterr().out
    assert main(["signals", "--target", "0.3"]) == 2
    assert "needs --signal" in capsys.readouterr().err
