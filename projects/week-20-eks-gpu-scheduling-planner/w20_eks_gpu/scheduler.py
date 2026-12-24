"""A small scheduler with the two phases of kube-scheduler: filter the nodes, then score them."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from .cluster import Node, Pod

Strategy = Literal["binpack", "spread"]


@dataclass
class NodeState:
    node: Node
    pods: list[Pod] = field(default_factory=list)

    @property
    def free_cpu(self) -> float:
        return self.node.cpu - sum(p.cpu for p in self.pods)

    @property
    def free_memory(self) -> float:
        return self.node.memory_gib - sum(p.memory_gib for p in self.pods)

    @property
    def free_gpus(self) -> int:
        return self.node.gpus - sum(p.gpus for p in self.pods)


@dataclass(frozen=True)
class Placement:
    pod: Pod
    node: str | None
    reasons: tuple[str, ...]  # one line in the style of a FailedScheduling event


def matches_selector(pod: Pod, node: Node) -> bool:
    return all(node.labels.get(key) == value for key, value in pod.node_selector.items())


def reasons_against(pod: Pod, state: NodeState, states: list[NodeState]) -> list[str]:
    """Why this pod cannot run here. An empty list means the node passes the filter."""
    node = state.node
    for taint in node.taints:
        if not any(t.covers(taint) for t in pod.tolerations):
            return [f"had untolerated taint {taint.key}"]
    if not matches_selector(pod, node):
        return ["didn't match the node selector"]
    short = []
    if pod.cpu > state.free_cpu:
        short.append("Insufficient cpu")
    if pod.memory_gib > state.free_memory:
        short.append("Insufficient memory")
    if pod.gpus:
        if pod.claim and node.devices != "dra":
            short.append("no DRA driver publishes devices for the claim")
        elif pod.claim and node.gpu_memory_gib < pod.min_gpu_memory_gib:
            short.append("no device matches the claim's memory selector")
        elif pod.claim and pod.gpus > state.free_gpus:
            short.append("all matching devices are already allocated")
        elif not pod.claim and (node.devices == "dra" or pod.gpus > state.free_gpus):
            # A DRA node does not advertise the counted resource, so to this pod it has none.
            short.append("Insufficient nvidia.com/gpu")
    if short:
        return short
    if pod.zone_max_skew is not None:
        counts = zone_counts(pod, states)
        if counts[node.zone] + 1 - min(counts.values()) > pod.zone_max_skew:
            return ["didn't match the topology spread constraint"]
    return []


def zone_counts(pod: Pod, states: list[NodeState]) -> dict[str, int]:
    """Pods of the same app per zone, counting only zones the pod's selector could use.

    Like Kubernetes by default, taints are ignored here. A zone whose nodes all refuse the pod
    still counts as empty, which can block every other zone.
    """
    zones = {s.node.zone: 0 for s in states if matches_selector(pod, s.node)}
    for state in states:
        if state.node.zone in zones:
            zones[state.node.zone] += sum(p.app == pod.app for p in state.pods)
    return zones


def score(pod: Pod, state: NodeState, strategy: Strategy) -> float:
    """How full the node would be. Bin-packing likes a high value, spreading a low one."""
    node = state.node
    parts = [
        1 - (state.free_cpu - pod.cpu) / node.cpu if node.cpu else 1,
        1 - (state.free_memory - pod.memory_gib) / node.memory_gib if node.memory_gib else 1,
    ]
    if node.gpus:
        # GPUs are the scarce part, so they weigh more than processor and memory together.
        parts += [1 - (state.free_gpus - pod.gpus) / node.gpus] * 3
    fullness = sum(parts) / len(parts)
    return fullness if strategy == "binpack" else -fullness


def place(pods: list[Pod], nodes: list[Node], strategy: Strategy = "binpack") -> list[Placement]:
    return place_on([NodeState(node) for node in nodes], pods, strategy)


def place_on(states: list[NodeState], pods: list[Pod], strategy: Strategy) -> list[Placement]:
    """Place pods one after another, as the real scheduler does. Earlier choices are final."""
    placements = []
    for pod in pods:
        refused: Counter[str] = Counter()
        candidates = []
        for state in states:
            reasons = reasons_against(pod, state, states)
            refused.update(reasons)
            if not reasons:
                candidates.append(state)
        if candidates:
            # Rounding and the name keep ties stable on every machine.
            best = min(candidates, key=lambda s: (-round(score(pod, s, strategy), 9), s.node.name))
            best.pods.append(pod)
            placements.append(Placement(pod, best.node.name, ()))
        else:
            lines = tuple(f"{count} {reason}" for reason, count in sorted(refused.items()))
            placements.append(Placement(pod, None, lines))
    return placements


def explain(placement: Placement, node_count: int) -> str:
    if placement.node:
        return f"{placement.pod.name} -> {placement.node}"
    reasons = ", ".join(placement.reasons) or "the cluster has no nodes"
    return f"{placement.pod.name}: 0/{node_count} nodes are available: {reasons}"
