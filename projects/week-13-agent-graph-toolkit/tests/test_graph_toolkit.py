import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w13_graph_toolkit.__main__ import main, tricky_plan
from w13_graph_toolkit.order import (
    CycleError,
    checkpoints,
    rescanning_order,
    topological_order,
)
from w13_graph_toolkit.plan import PlanBuilder, PlanError, Steps, load_plan
from w13_graph_toolkit.route import Link, Route, cheapest_route
from w13_graph_toolkit.scale import ladder_work, layered_plan, measure
from w13_graph_toolkit.schedule import (
    STRATEGIES,
    best_schedule,
    critical_path,
    schedule,
)
from w13_graph_toolkit.walk import blast_radius, upstream


@st.composite
def plans(draw, max_tasks=6):
    """Random acyclic plans, with tasks added in a random order."""
    count = draw(st.integers(1, max_tasks))
    names = draw(st.permutations("abcdefgh"[:count]))
    rows = []
    for n, name in enumerate(names):
        needs = [other for other in names[:n] if draw(st.booleans())]
        rows.append((name, draw(st.integers(1, 5)), needs))
    builder = PlanBuilder()
    for row in draw(st.permutations(rows)):
        builder.task(*row)
    return builder.build()


@st.composite
def link_lists(draw):
    stops = st.sampled_from("abcde")
    number = st.integers(0, 6)
    return draw(st.lists(st.builds(Link, stops, stops, number, number), max_size=9))


def all_paths(plan, start):
    """Brute force: every chain of tasks from start."""
    yield (start,)
    for following in plan.unlocks[start]:
        for rest in all_paths(plan, following):
            yield (start, *rest)


def is_valid_order(plan, order):
    place = {task: n for n, task in enumerate(order)}
    return sorted(order) == sorted(plan.minutes) and all(
        place[need] < place[task] for task, needs in plan.needs.items() for need in needs
    )


# Order and cycles


@given(plans())
def test_both_orders_respect_every_dependency(plan):
    assert is_valid_order(plan, topological_order(plan))
    assert is_valid_order(plan, rescanning_order(plan))


@given(st.dictionaries(st.sampled_from("abcde"), st.sets(st.sampled_from("abcde")), min_size=1))
def test_cycles_are_found_exactly_when_no_order_exists(needs):
    builder = PlanBuilder()
    for task, others in needs.items():
        builder.task(task, 1, sorted(others & needs.keys()))
    plan = builder.build()
    possible = any(is_valid_order(plan, order) for order in itertools.permutations(needs))
    try:
        topological_order(plan)
    except CycleError as exc:
        assert not possible
        assert exc.cycle[0] == exc.cycle[-1]
        assert all(b in plan.unlocks[a] for a, b in itertools.pairwise(exc.cycle))
        assert len(set(exc.cycle)) == len(exc.cycle) - 1
    else:
        assert possible


def test_cycle_message_leaves_out_innocent_tasks():
    builder = PlanBuilder().task("a", 1, ["c"]).task("b", 1, ["a"]).task("c", 1, ["b"])
    plan = builder.task("later", 1, ["a"]).build()
    with pytest.raises(CycleError) as caught:
        topological_order(plan)
    assert "later" not in str(caught.value)


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda b: b.task("a", 1, ["ghost"]).build(), "unknown task 'ghost'"),
        (lambda b: b.task("a").task("a"), "defined twice"),
        (lambda b: b.task("a", 0), "at least one minute"),
    ],
)
def test_builder_rejects_bad_plans(build, message):
    with pytest.raises(PlanError, match=message):
        build(PlanBuilder())


def test_empty_and_very_long_plans_work():
    assert topological_order(PlanBuilder().build()) == []
    assert critical_path(PlanBuilder().build()) == (0, [])
    builder = PlanBuilder().task("0")
    for n in range(1, 5000):
        builder.task(str(n), 1, [str(n - 1)])
    assert len(blast_radius(builder.build(), "0")) == 4999


# Time


@given(plans())
def test_critical_path_is_the_longest_chain(plan):
    lengths = [sum(plan.minutes[t] for t in p) for s in plan.minutes for p in all_paths(plan, s)]
    found = critical_path(plan)
    assert found.minutes == max(lengths) == sum(plan.minutes[t] for t in found.tasks)
    assert all(b in plan.unlocks[a] for a, b in itertools.pairwise(found.tasks))


@given(plans(), st.integers(1, 4), st.sampled_from(sorted(STRATEGIES)))
def test_schedules_respect_needs_and_workers(plan, workers, rule):
    result = schedule(plan, workers, STRATEGIES[rule])
    at = {s.task: s for s in result.slots}
    assert at.keys() == plan.minutes.keys()
    assert all(at[n].end <= at[t].start for t, needs in plan.needs.items() for n in needs)
    for one, two in itertools.combinations(result.slots, 2):
        assert one.worker != two.worker or one.end <= two.start or two.end <= one.start
    assert result.minutes == max(s.end for s in result.slots)
    assert {s.worker for s in result.slots} <= set(range(1, workers + 1))


@settings(max_examples=40, deadline=None)
@given(plans(max_tasks=5), st.integers(1, 3), st.sampled_from(sorted(STRATEGIES)))
def test_no_rule_is_worse_than_the_proven_bound(plan, workers, rule):
    best = best_schedule(plan, workers).minutes
    found = schedule(plan, workers, STRATEGIES[rule]).minutes
    assert max(critical_path(plan).minutes, sum(plan.minutes.values()) / workers) <= best
    assert best <= found <= (2 - 1 / workers) * best


def test_the_usual_rule_can_miss_the_best_schedule():
    assert schedule(tricky_plan(), 2).minutes == 7
    assert best_schedule(tricky_plan(), 2).minutes == 6


def test_impossible_requests_are_refused():
    with pytest.raises(PlanError, match="at least one worker"):
        schedule(tricky_plan(), 0)
    with pytest.raises(PlanError, match="limited to 8"):
        best_schedule(load_plan(), 2)


# Reach


@given(plans(), st.data())
def test_blast_radius_and_upstream_match_brute_force(plan, data):
    task = data.draw(st.sampled_from(sorted(plan.minutes)))
    reached = {t for path in all_paths(plan, task) for t in path} - {task}
    assert set(blast_radius(plan, task)) == reached
    assert all(task in upstream(plan, other) for other in reached)


@given(plans(), st.data())
def test_checkpoints_are_the_tasks_every_route_shares(plan, data):
    names = st.sampled_from(sorted(plan.minutes))
    start, goal = data.draw(names), data.draw(names)
    routes = [set(p) for p in all_paths(plan, start) if p[-1] == goal]
    shared = set.intersection(*routes) if routes else set()
    assert set(checkpoints(plan, start, goal)) == shared


# Routes


def best_by_brute_force(links, limit):
    found = [Route(0, 0, ("a",))]
    for route in found:
        for link in links:
            if link.source == route.stops[-1] and link.target not in route.stops:
                stops = (*route.stops, link.target)
                found.append(Route(route.cost + link.cost, route.ms + link.ms, stops))
    good = [r[:2] for r in found if r.stops[-1] == "e" and r.ms <= limit]
    return min(good, default=None)


@given(link_lists(), st.integers(0, 20))
def test_cheapest_route_matches_brute_force(links, limit):
    found = cheapest_route(links, "a", "e", limit)
    assert (found[:2] if found else None) == best_by_brute_force(links, limit)


def test_a_tighter_limit_buys_a_faster_route():
    links = [Link("a", "b", 1, 9), Link("a", "b", 5, 2), Link("b", "e", 1, 1)]
    results = [cheapest_route(links, "a", "e", limit) for limit in (10, 9, 2)]
    assert [r and r.cost for r in results] == [2, 6, None]


def test_negative_costs_are_refused():
    with pytest.raises(PlanError, match="negative"):
        cheapest_route([Link("a", "e", -1, 1)], "a", "e")


# Counted work


@given(plans())
def test_linear_algorithms_stay_within_a_constant_times_the_plan_size(plan):
    order, path, check = Steps(), Steps(), Steps()
    topological_order(plan, order)
    critical_path(plan, path)
    checkpoints(plan, min(plan.minutes), max(plan.minutes), check)
    assert order.count == plan.size
    assert path.count == 2 * plan.size
    assert check.count <= 4 * plan.size


def test_rescanning_grows_with_the_square_and_kahn_does_not():
    small, large = measure(200), measure(800)
    growth = large.size / small.size
    assert large.order / small.order == growth
    assert large.rescan / small.rescan > 3 * growth
    assert layered_plan(50).minutes == layered_plan(50).minutes


def test_route_search_can_explode():
    assert ladder_work(12) > 12 * ladder_work(8)


def test_command_line_explains_bad_plans(tmp_path, capsys):
    path = tmp_path / "plan.json"
    path.write_text('{"tasks": [{"name": "a", "minutes": 1, "needs": ["a"]}]}')
    assert main(["--plan", str(path), "schedule"]) == 2
    assert "a -> a" in capsys.readouterr().err
    path.write_text("[]")
    assert main(["--plan", str(path), "impact", "a"]) == 2
