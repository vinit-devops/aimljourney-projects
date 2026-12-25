import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w22_eks_operations.__main__ import main
from w22_eks_operations.access import Account, load_account, load_cases, trace
from w22_eks_operations.cluster import Plan, simulate
from w22_eks_operations.iam import Policy, Request, evaluate
from w22_eks_operations.network import Address, NetworkPolicy, PodEnd, Port, reachable
from w22_eks_operations.rollout import Limits, Window, judge, load_profiles, roll_out

ACCOUNT = load_account()
CASES = {case.id: case for case in load_cases()}
PROFILES = load_profiles()


def policy(*statements: dict) -> Policy:
    filled = [{"Sid": f"s{i}", **s} for i, s in enumerate(statements)]
    return Policy.model_validate({"Version": "2012-10-17", "Statement": filled})


def ask(
    rules: Policy, action: str = "s3:GetObject", resource: str = "arn:aws:s3:::m/a", **tags: str
) -> bool:
    context = {f"aws:PrincipalTag/{k}": v for k, v in tags.items()}
    return evaluate(Request("role", action, resource, context), [rules]).allowed


ALLOW_ALL = {"Effect": "Allow", "Action": "*", "Resource": "*"}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_each_request_stops_where_expected(case):
    last = trace(ACCOUNT, case)[-1]
    if case.id == "embed-reads-own":  # the misconfiguration this project ships on purpose
        assert (last.name, last.passed, case.intended) == ("agent", False, True)
        return
    assert last.passed == case.intended
    assert case.stops_at == ("none" if last.passed else last.name)


def test_same_role_reads_only_its_own_namespace():
    own, other = trace(ACCOUNT, CASES["chat-reads-own"]), trace(ACCOUNT, CASES["chat-reads-embed"])
    assert own[0].reason == other[0].reason == "role model-reader"
    assert own[-1].passed and other[-1].reason == "no statement allows it"


@given(st.permutations(range(3)))
def test_explicit_deny_wins_in_any_order(order):
    statements = [
        ALLOW_ALL,
        {"Effect": "Deny", "Action": "s3:Get*", "Resource": "arn:aws:s3:::m/*"},
        {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::m/a"},
    ]
    rules = policy(*(statements[i] for i in order))
    assert not ask(rules)
    assert ask(rules, action="s3:PutObject")


@given(st.text(max_size=20), st.text(max_size=20))
def test_nothing_is_allowed_without_a_matching_allow(action, resource):
    assert not ask(policy({"Effect": "Deny", "Action": "*", "Resource": "x"}), action, resource)


def test_actions_ignore_case_and_resources_do_not():
    rules = policy({"Effect": "Allow", "Action": "S3:getobject", "Resource": "arn:aws:s3:::m/?"})
    assert ask(rules)
    assert not ask(rules, resource="arn:aws:s3:::M/a")
    assert not ask(rules, resource="arn:aws:s3:::m/ab")


def test_a_wildcard_inside_a_tag_is_only_text():
    rules = policy(
        {"Effect": "Allow", "Action": "*", "Resource": "arn:aws:s3:::m/${aws:PrincipalTag/team}/x"}
    )
    assert ask(rules, resource="arn:aws:s3:::m/red/x", team="red")
    assert not ask(rules, resource="arn:aws:s3:::m/red/x", team="*")
    assert not ask(rules, resource="arn:aws:s3:::m/red/x")


def test_missing_key_fails_equals_but_passes_not_equals():
    key = {"aws:PrincipalTag/team": "red"}
    equals = policy({**ALLOW_ALL, "Condition": {"StringEquals": key}})
    differs = policy({**ALLOW_ALL, "Condition": {"StringNotEquals": key}})
    assert not ask(equals) and ask(equals, team="red")
    assert ask(differs) and not ask(differs, team="red")


@pytest.mark.parametrize(
    "extra", [{"NotAction": "s3:*"}, {"Condition": {"IpAddress": {"aws:SourceIp": "10.0.0.0/8"}}}]
)
def test_unsupported_policy_elements_are_refused(extra):
    with pytest.raises(ValidationError):
        policy({**ALLOW_ALL, **extra})


def test_bucket_policy_without_principal_is_refused():
    raw = ACCOUNT.model_dump(by_alias=True)
    raw["bucket_policy"]["Statement"][0]["Principal"] = None
    with pytest.raises(ValidationError, match="needs a Principal"):
        Account.model_validate(raw)


def test_pods_are_open_until_a_policy_selects_them():
    server, client = PodEnd("chat", {"app": "chat-server"}), PodEnd("sales", {"app": "web"})
    assert reachable([], client, server, Port(port=8000))[0]
    assert not reachable(ACCOUNT.network_policies, client, server, Port(port=8000))[0]
    gateway = PodEnd("gateway", {"app": "gateway"})
    assert reachable(ACCOUNT.network_policies, gateway, server, Port(port=8000))[0]
    assert not reachable(ACCOUNT.network_policies, gateway, server, Port(port=22))[0]


def test_node_metadata_address_is_blocked_while_the_agent_is_open():
    server = PodEnd("chat", {"app": "chat-server"})
    for ip, expected in [("169.254.169.254", False), ("169.254.170.23", True)]:
        assert (
            reachable(ACCOUNT.network_policies, server, Address(ip), Port(port=80))[0] is expected
        )


def test_ip_block_exceptions_and_pod_selector_scope():
    rules = NetworkPolicy.model_validate(
        {
            "name": "p",
            "namespace": "a",
            "podSelector": {},
            "policyTypes": ["Egress"],
            "egress": [
                {
                    "peers": [
                        {"ipBlock": {"cidr": "10.0.0.0/8", "except": ["10.1.0.0/16"]}},
                        {"podSelector": {"matchLabels": {"app": "db"}}},
                    ]
                }
            ],
        }
    )
    pod, port = PodEnd("a", {}), Port(port=5432)
    assert reachable([rules], pod, Address("10.2.0.1"), port)[0]
    assert not reachable([rules], pod, Address("10.1.0.1"), port)[0]
    assert reachable([rules], pod, PodEnd("a", {"app": "db"}), port)[0]
    # The same label in another namespace is a different pod.
    assert not reachable([rules], pod, PodEnd("b", {"app": "db"}), port)[0]


@pytest.mark.parametrize(
    ("version", "reason"),
    [("v2-errors", "errors"), ("v2-slow-tail", "p95"), ("v2-no-start", "health checks")],
)
def test_bad_versions_are_rolled_back_at_the_first_step(version, reason):
    records = roll_out(PROFILES[version], PROFILES["stable"])
    assert records[-1].action == "rollback" and reason in records[-1].reason
    assert {r.percent for r in records} == {5}


def test_good_version_is_released_whatever_the_seed():
    released = [
        roll_out(PROFILES["v2-good"], PROFILES["stable"], seed=s)[-1].action == "promote"
        for s in range(10)
    ]
    assert all(released)


def test_slow_leak_needs_a_longer_bake():
    quick = roll_out(PROFILES["v2-leak"], PROFILES["stable"], bake_windows=2)
    patient = roll_out(PROFILES["v2-leak"], PROFILES["stable"], bake_windows=4)
    assert quick[-1].action == "promote"
    assert patient[-1].action == "rollback" and "GPU memory" in patient[-1].reason


def test_too_little_traffic_is_never_promoted():
    records = roll_out(PROFILES["v2-good"], PROFILES["stable"], requests_per_window=1000)
    assert [r.action for r in records] == ["hold", "hold", "hold", "rollback"]


def test_a_handful_of_extra_errors_is_not_proof():
    stable = Window(4000, 40, 700, 0.8, True)
    assert judge(Window(200, 4, 700, 0.8, True), stable, Limits())[0] == "promote"
    assert judge(Window(2000, 40, 700, 0.8, True), stable, Limits())[0] == "rollback"


@pytest.mark.parametrize("incident", ["pod-crash", "node-loss", "drain"])
def test_every_incident_recovers_with_the_default_plan(incident):
    assert simulate(incident).finished


def test_budget_limits_a_drain_but_not_a_lost_node():
    drain, loss = simulate("drain"), simulate("node-loss")
    assert drain.lowest_serving == 3 and drain.short_seconds == 0
    assert loss.lowest_serving == 2 and loss.short_seconds > 0


def test_budget_equal_to_replicas_blocks_every_drain():
    report = simulate("drain", Plan(min_available=4))
    assert not report.finished and "budget allows no eviction" in report.log[-1]


@given(st.integers(1, 6), st.integers(2, 4), st.integers(0, 6))
def test_drain_never_breaks_the_budget(replicas, nodes, minimum):
    plan = Plan(replicas=replicas, nodes=nodes, min_available=minimum)
    started_with = min(replicas, nodes * plan.gpus_per_node)
    assert simulate("drain", plan).lowest_serving >= min(minimum, started_with)


def test_cli_flags_the_unintended_denial_and_bad_input(capsys):
    assert main(["access"]) == 1
    assert "intended: 1" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["rollout", "v2-good", "--bake", "0"])
