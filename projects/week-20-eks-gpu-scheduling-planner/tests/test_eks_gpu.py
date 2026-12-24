import copy
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from w20_eks_gpu.__main__ import main
from w20_eks_gpu.capabilities import is_supported, load_matrix, version_key
from w20_eks_gpu.cluster import (
    FIXTURES,
    Compute,
    Devices,
    Node,
    Pod,
    Taint,
    Toleration,
    load_instance_types,
    load_nodes,
    load_pods,
)
from w20_eks_gpu.lint import lint
from w20_eks_gpu.manifest import Model, build, cpu_quantity, memory_gib, pods_from, smallest_gpu
from w20_eks_gpu.provision import provision
from w20_eks_gpu.scheduler import explain, place

NODES = load_nodes()
PODS = {p.name: p for p in load_pods()}
TYPES = load_instance_types()


def bundle_for(devices: Devices = "plugin", compute: Compute = "auto", replicas=2, **model):
    chosen = Model(**model)
    gpu = smallest_gpu(chosen, TYPES)
    return build(chosen, gpu, compute=compute, devices=devices, replicas=replicas)


def server_of(bundle):
    deployment = next(i for i in bundle["items"] if i["kind"] == "Deployment")
    return deployment["spec"]["template"]["spec"]["containers"][0]


def test_binpacking_leaves_room_for_the_large_pod():
    pods = [PODS["embed-1"], PODS["embed-2"], PODS["reranker"]]
    assert place(pods, NODES, "spread")[-1].node is None
    assert place(pods, NODES, "binpack")[-1].node == "gpu-b"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("forgot-toleration", "3 had untolerated taint nvidia.com/gpu"),
        ("wrong-label", "4 didn't match the node selector"),
        ("too-big-claim", "1 no device matches the claim's memory selector"),
        ("memory-hog", "4 Insufficient memory"),
    ],
)
def test_pending_pod_names_the_reason_for_every_node(name, expected):
    placement = place([PODS[name]], NODES)[0]
    assert placement.node is None
    assert expected in explain(placement, len(NODES))


def test_counted_request_cannot_use_a_dra_node():
    dra_only = [n for n in NODES if n.devices == "dra"]
    assert place([PODS["embed-1"]], dra_only)[0].reasons == ("1 Insufficient nvidia.com/gpu",)
    assert place([PODS["chat-by-claim"]], dra_only)[0].node == "gpu-c"


def test_toleration_must_match_value_and_effect():
    taint = Taint(key="team", value="search")
    assert Toleration(key="team", value="search").covers(taint)
    assert Toleration(operator="Exists").covers(taint)
    assert not Toleration(key="team", value="ads").covers(taint)
    assert not Toleration(key="team", operator="Exists", effect="NoExecute").covers(taint)


def test_zone_rule_blocks_a_full_zone_pair_even_with_free_gpus():
    zone_a = Node(name="n", zone="a", cpu=40, memory_gib=100)
    tiny_b = Node(name="m", zone="b", cpu=1, memory_gib=100)
    pod = Pod(name="p", app="chat", cpu=1, memory_gib=1, zone_max_skew=1)
    placements = place([pod] * 4, [zone_a, tiny_b])
    assert [p.node for p in placements].count(None) == 1
    assert "topology spread" in " ".join(placements[-1].reasons)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.tuples(st.integers(0, 9), st.integers(0, 60), st.integers(0, 4)), max_size=20),
    st.sampled_from(["binpack", "spread"]),
)
def test_no_node_is_ever_overcommitted(sizes, strategy):
    tolerate = (Toleration(operator="Exists"),)
    pods = [
        Pod(name=f"p{i}", cpu=c, memory_gib=m, gpus=g, tolerations=tolerate)
        for i, (c, m, g) in enumerate(sizes)
    ]
    placements = place(pods, NODES, strategy)
    assert len(placements) == len(pods)
    for node in NODES:
        mine = [p.pod for p in placements if p.node == node.name]
        assert sum(p.cpu for p in mine) <= node.cpu
        assert sum(p.memory_gib for p in mine) <= node.memory_gib
        assert sum(p.gpus for p in mine) <= node.gpus


@pytest.mark.parametrize("compute", ["auto", "karpenter"])
@pytest.mark.parametrize("devices", ["plugin", "dra"])
def test_generated_manifest_is_clean_and_schedulable_on_new_nodes(compute, devices):
    bundle = bundle_for(devices, compute)
    assert lint(bundle) == []
    plan = provision(pods_from(bundle), TYPES, compute=compute, devices=devices)
    assert plan.unsolved == {}
    assert {node.zone for node, _, _ in plan.nodes} == {"a", "b"}


def test_device_class_is_included_only_when_nobody_else_creates_it():
    kinds = {c: [i["kind"] for i in bundle_for("dra", c)["items"]] for c in ("auto", "karpenter")}
    assert "DeviceClass" in kinds["auto"]
    assert "DeviceClass" not in kinds["karpenter"]


def test_claim_carries_the_memory_need_that_a_count_cannot():
    counted = pods_from(bundle_for("plugin"))[0]
    claimed = pods_from(bundle_for("dra"))[0]
    assert (counted.claim, counted.min_gpu_memory_gib) == (False, 0)
    assert (claimed.claim, claimed.min_gpu_memory_gib) == (True, 34)
    assert counted.gpus == claimed.gpus == 1


def test_model_that_fits_no_gpu_must_be_split():
    with pytest.raises(ValueError, match="split the model"):
        smallest_gpu(Model(weights_gib=60), TYPES)
    assert smallest_gpu(Model(weights_gib=60, gpus=2), TYPES) == "l40s"


def test_provisioning_keeps_zones_balanced_and_respects_the_limit():
    pods = pods_from(bundle_for(replicas=6, weights_gib=8, cache_gib=8))
    plan = provision(pods, TYPES, compute="auto")
    per_zone = {node.zone: 0 for node, _, _ in plan.nodes}
    for node, _, names in plan.nodes:
        per_zone[node.zone] += len(names)
    assert per_zone == {"a": 3, "b": 3}
    limited = provision(pods, TYPES, compute="auto", max_gpus=4)
    assert set(limited.unsolved.values()) == {"the NodePool limit of 4 GPUs is reached"}
    assert sum(kind.gpus for _, kind, _ in limited.nodes) <= 4


def test_buying_nodes_does_not_help_a_pod_without_a_toleration():
    plan = provision([PODS["forgot-toleration"]], TYPES)
    assert plan.nodes == []
    assert "untolerated taint" in plan.unsolved["forgot-toleration"]


def test_careless_manifest_is_caught_in_every_area():
    findings = lint(json.loads((FIXTURES / "unsafe-deployment.json").read_text()))
    text = "\n".join(f.message for f in findings)
    assert {f.area for f in findings} == {"security", "operations", "gpu"}
    for expected in ("privileged", "HF_TOKEN", "vLLM expects 2 GPUs", "not pinned", "hostNetwork"):
        assert expected in text


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda c: c["securityContext"].update(privileged=True), "privileged"),
        (lambda c: c["securityContext"].update(runAsNonRoot=False), "may run as root"),
        (lambda c: c["resources"]["requests"].update({"nvidia.com/gpu": 2}), "differ"),
        (lambda c: c["resources"].update(claims=[{"name": "x"}]), "by count and by claim"),
        (lambda c: c.pop("startupProbe"), "startup probe"),
    ],
)
def test_each_single_mistake_is_reported(change, message):
    bundle = copy.deepcopy(bundle_for())
    change(server_of(bundle))
    assert any(message in f.message for f in lint(bundle))


def test_disruption_budget_that_blocks_draining_is_reported():
    bundle = bundle_for()
    budget = next(i for i in bundle["items"] if i["kind"] == "PodDisruptionBudget")
    budget["spec"] = {"minAvailable": 2, "selector": budget["spec"]["selector"]}
    assert any("never lets a node drain" in f.message for f in lint(bundle))


def test_capability_depends_on_the_version_as_a_number():
    matrix = load_matrix()
    assert not is_supported(matrix, "auto", "dra", "1.35")
    assert is_supported(matrix, "auto", "dra", "1.36")
    assert is_supported(matrix, "karpenter", "dra", "1.34")
    assert version_key("1.9") < version_key("1.36")
    assert all(row.source.startswith("https://") for row in matrix.rows)


def test_quantities_and_misspelled_fields():
    assert cpu_quantity("3500m") == 3.5
    assert memory_gib("512Mi") == 0.5
    with pytest.raises(ValueError, match="unsupported memory"):
        memory_gib("30GB")
    with pytest.raises(ValidationError):
        Pod.model_validate({"name": "x", "cpu": 1, "memory_gib": 1, "gpu": 1})


def test_cli_exit_codes(capsys):
    assert main(["lint", str(FIXTURES / "unsafe-deployment.json")]) == 1
    assert main(["manifest", "--devices", "dra", "--kubernetes", "1.35"]) == 2
    assert "not supported" in capsys.readouterr().err
    assert main(["manifest", "--devices", "dra"]) == 0
    assert json.loads(capsys.readouterr().out)["kind"] == "List"
