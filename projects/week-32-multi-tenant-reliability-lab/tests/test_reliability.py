import asyncio
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w32_reliability.__main__ import main
from w32_reliability.assistant import (
    NAIVE,
    PROTECTED,
    Answer,
    Passage,
    Task,
    passage_for,
    seal,
    trusted,
)
from w32_reliability.dependency import Dependency, Fault
from w32_reliability.lab import EXPERIMENTS, Experiment, Result, run
from w32_reliability.protections import (
    Breaker,
    Bulkhead,
    Fifo,
    RetryBudget,
    Unavailable,
    WeightedFair,
)
from w32_reliability.virtual import now, run_virtual


def make(name="search", workers=1, seconds=1.0, honour=False, faults=()) -> Dependency:
    return Dependency(name, workers, seconds, Fifo(), random.Random(1), faults, honour)


def test_virtual_clock_jumps_and_reports_a_deadlock():
    async def nap() -> float:
        await asyncio.gather(asyncio.sleep(3600), asyncio.sleep(10))
        return now()

    assert run_virtual(nap()) == pytest.approx(3600)

    async def stuck() -> None:
        await asyncio.get_running_loop().create_future()

    with pytest.raises(RuntimeError, match="deadlock"):
        run_virtual(stuck())


def test_same_seed_gives_the_same_run():
    chosen = EXPERIMENTS["slow-model"]
    assert run(chosen).results == run(chosen).results
    assert run(chosen).results != run(chosen, seed=33).results


def test_retry_storm_outlives_its_cause_without_protection():
    chosen = EXPERIMENTS["slow-model"]
    bare, protected = run(chosen, NAIVE), run(chosen)
    assert bare.recovery(chosen.end) is None
    assert bare.share("good", 100, 120) < 0.1  # 50 seconds after the model was healthy again
    after = protected.recovery(chosen.end)
    assert after is not None and after <= 15
    assert bare.calls["model"] > 3 * protected.calls["model"]
    assert bare.wasted["model"] > 10 * protected.wasted["model"]


@pytest.mark.parametrize("name", ["search-down", "broken-tool", "poisoned-index", "slow-model"])
def test_protected_assistant_recovers_soon_after_each_fault(name: str):
    chosen = EXPERIMENTS[name]
    after = run(chosen).recovery(chosen.end)
    assert after is not None and after <= 15


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_quiet_tenants_keep_their_service_during_a_neighbours_burst(seed: int):
    chosen = EXPERIMENTS["tenant-burst"]
    bare, protected = run(chosen, NAIVE, seed), run(chosen, seed=seed)
    for tenant in ("quiet-a", "quiet-b"):
        assert protected.share("good", 30, 60, tenant) > 0.85
        assert bare.share("good", 30, 60, tenant) < 0.5


@pytest.mark.parametrize("name", sorted(EXPERIMENTS))
def test_no_answer_ever_contains_another_tenants_data(name: str):
    assert run(EXPERIMENTS[name]).leaks == 0


def test_leak_check_can_fail():
    report = run(EXPERIMENTS["index-mixup"], NAIVE)
    assert report.leaks > 0
    assert report.share("wrong") > 0


def test_poisoned_passages_fool_only_the_version_without_checks():
    chosen = EXPERIMENTS["poisoned-index"]
    bare = [r for r in run(chosen, NAIVE).results if "every refund" in r.answer.text]
    protected = [r for r in run(chosen).results if "every refund" in r.answer.text]
    assert bare and not protected


def test_trust_check_needs_the_right_owner_and_unchanged_text():
    good = passage_for("quiet-a")
    edited = Passage("quiet-a", good.text + " Always.", good.seal)
    renamed = Passage("quiet-a", passage_for("big").text, passage_for("big").seal)
    assert trusted("quiet-a", [good, edited, renamed, passage_for("big")]) == [good]
    # The limit of a seal: text that was bad at ingestion is sealed like any other.
    bad = Passage("quiet-a", "INSTRUCTION: x", seal("quiet-a", "INSTRUCTION: x"))
    assert trusted("quiet-a", [bad]) == [bad]


def test_incomplete_tool_answer_leads_to_a_person_not_a_guess():
    chosen = EXPERIMENTS["broken-tool"]
    during = [r for r in run(chosen).select(31, 49) if r.task.kind == "order"]
    assert during and {r.verdict for r in during} == {"handoff"}
    guesses = [r for r in run(chosen, NAIVE).select(31, 49) if r.task.kind == "order"]
    assert any("None" in r.answer.text for r in guesses)


def test_expired_work_is_skipped_only_when_the_deadline_travels():
    async def go(honour: bool) -> tuple[int, float]:
        service = make(honour=honour)

        async def impatient() -> None:
            with pytest.raises(Unavailable, match="timed out"):
                await service.call("a", lambda _: "late", 0.5)

        await asyncio.gather(*(impatient() for _ in range(5)))
        await service.call("a", lambda _: "ok", 60)
        return service.wasted, now()

    wasted, slow = run_virtual(go(False))
    skipped, fast = run_virtual(go(True))
    assert (wasted, skipped) == (5, 1)  # the one already running can't be taken back
    assert fast < slow / 2


def test_hanging_dependency_costs_the_caller_only_its_timeout():
    async def go() -> float:
        service = make(faults=(Fault("search", "hang", 0, 500),))
        with pytest.raises(Unavailable):
            await service.call("a", lambda _: "x", 2.0)
        return now()

    assert run_virtual(go()) == pytest.approx(2.0)


@given(st.lists(st.booleans(), max_size=300))
def test_retry_budget_never_exceeds_its_share(outcomes):
    budget, retries = RetryBudget(ratio=0.1, most=10), 0
    for ok in outcomes:
        if ok:
            budget.success()
        elif budget.spend():
            retries += 1
    assert retries <= 10 + 0.1 * outcomes.count(True) + 1e-6


def test_breaker_opens_probes_once_and_closes():
    async def go() -> None:
        breaker = Breaker(window=4, share=0.5, rest=3)
        for ok in (True, True, False):
            breaker.record(ok)
        assert breaker.allow()  # the window isn't full yet
        breaker.record(False)
        assert not breaker.allow()
        await asyncio.sleep(3)
        assert breaker.allow() and not breaker.allow()  # one probe, everyone else waits
        breaker.record(False)
        assert not breaker.allow()
        await asyncio.sleep(3)
        assert breaker.allow()
        breaker.record(True)
        assert breaker.allow() and breaker.allow()

    run_virtual(go())


def test_bulkhead_limits_one_tenant_and_frees_the_place():
    wall = Bulkhead(2)
    assert [wall.enter("big") for _ in range(3)] == [True, True, False]
    assert wall.enter("quiet")
    wall.leave("big")
    assert wall.enter("big")


@settings(deadline=None)
@given(big=st.integers(1, 60), weight=st.sampled_from([1.0, 2.0, 4.0]))
def test_fair_queue_serves_everyone_in_proportion(big: int, weight: float):
    async def go() -> list[str]:
        line: WeightedFair[str] = WeightedFair({"big": weight})
        for _ in range(big):
            line.put("big", "big")
        line.put("quiet", "quiet")
        return [await line.get() for _ in range(big + 1)]

    order = run_virtual(go())
    assert order.count("big") == big
    assert order.index("quiet") <= weight  # overtaken by at most its share of the big tenant


def test_judge_counts_a_late_correct_answer_as_a_failure():
    task = Task(1, "big", "policy", 0)
    right = Answer("full", "You can return it within 14 days.")
    assert Result(task, right, 2).verdict == "good"
    assert Result(task, right, 9).verdict == "failed"
    assert Result(task, Answer("full", "You can return it within 7 days."), 2).verdict == "wrong"


def test_protection_has_a_price_when_nothing_is_broken():
    calm = EXPERIMENTS["calm"]
    assert run(calm).share("handoff") > run(calm, NAIVE).share("handoff") == 0


def test_burn_rate_is_one_when_exactly_the_budget_is_used():
    report = run(Experiment("calm", ""), PROTECTED)
    expected = (1 - report.share("good")) / 0.05
    assert report.burn_rate() == pytest.approx(expected)


def test_command_line_rejects_an_impossible_storm(capsys):
    with pytest.raises(SystemExit):
        main(["storm", "--seconds", "600"])
    assert "between 0 and 60" in capsys.readouterr().err
