"""Buy nodes for pods that found no room, in the spirit of Karpenter but far simpler."""

import math
from dataclasses import dataclass

from .cluster import Compute, Devices, InstanceType, Node, Pod, Taint
from .scheduler import NodeState, place_on, reasons_against

GPU_TAINT = Taint(key="nvidia.com/gpu")
# Room kept for the kubelet, the operating system and daemon pods. An assumption, not an AWS figure.
SYSTEM_CPU = 0.5
SYSTEM_MEMORY_GIB = 3.0
GPU_LABEL: dict[Compute, str] = {
    "auto": "eks.amazonaws.com/instance-gpu-name",
    "karpenter": "karpenter.k8s.aws/instance-gpu-name",
}


@dataclass(frozen=True)
class Plan:
    nodes: list[tuple[Node, InstanceType, list[str]]]
    unsolved: dict[str, str]

    @property
    def hour_price(self) -> float:
        return sum(kind.hour_price for _, kind, _ in self.nodes)


def new_node(
    kind: InstanceType, number: int, zone: str, compute: Compute, devices: Devices
) -> Node:
    return Node(
        name=f"new-{number}",
        zone=zone,
        cpu=kind.cpu - SYSTEM_CPU,
        memory_gib=kind.memory_gib - SYSTEM_MEMORY_GIB,
        gpus=kind.gpus,
        gpu_name=kind.gpu_name,
        gpu_memory_gib=kind.gpu_memory_gib,
        devices=devices,
        taints=(GPU_TAINT,),
        extra_labels={GPU_LABEL[compute]: kind.gpu_name},
    )


def provision(
    pods: list[Pod],
    types: list[InstanceType],
    *,
    zones: tuple[str, ...] = ("a", "b"),
    compute: Compute = "karpenter",
    devices: Devices = "plugin",
    max_gpus: int = 8,
) -> Plan:
    """For each pod: reuse a planned node if possible, otherwise try every type and keep one.

    The kept type has the lowest price per pod it could hold, capped by how many identical pods
    are still waiting. `max_gpus` is the safety limit a NodePool should always have.
    """
    states: list[NodeState] = []
    bought: dict[str, InstanceType] = {}
    unsolved: dict[str, str] = {}
    for index, pod in enumerate(pods):
        markers = _zone_markers(pod, zones)
        if place_on([*states, *markers], [pod], "binpack")[0].node:
            continue
        options = []
        reasons: set[str] = set()
        for kind in types:
            for zone in zones:
                empty = NodeState(new_node(kind, len(states) + 1, zone, compute, devices))
                against = reasons_against(pod, empty, [*states, empty, *markers])
                if against:
                    reasons.update(against)
                    continue
                waiting = sum(p.model_copy(update={"name": pod.name}) == pod for p in pods[index:])
                holds = min(_capacity(pod, empty), waiting)
                if pod.zone_max_skew is not None:
                    # Spreading sends only a share of the waiting pods to this zone.
                    holds = min(holds, math.ceil(waiting / len(zones)))
                options.append((kind.hour_price / holds, kind.name, zone, kind, empty))
        used = sum(kind.gpus for kind in bought.values())
        affordable = [o for o in options if used + o[3].gpus <= max_gpus]
        if not affordable:
            limit = f"the NodePool limit of {max_gpus} GPUs is reached"
            unsolved[pod.name] = limit if options else "; ".join(sorted(reasons))
            continue
        *_, kind, state = min(affordable, key=lambda o: o[:3])
        state.pods.append(pod)
        states.append(state)
        bought[state.node.name] = kind
    return Plan([(s.node, bought[s.node.name], [p.name for p in s.pods]) for s in states], unsolved)


def _zone_markers(pod: Pod, zones: tuple[str, ...]) -> list[NodeState]:
    """Nodes without any capacity, so that a zone nobody has bought in yet counts as empty.

    Without them, the first zone would look like the only one and take every replica.
    """
    return [
        NodeState(Node(name=f"~{z}", zone=z, cpu=0, memory_gib=0, extra_labels=pod.node_selector))
        for z in zones
    ]


def _capacity(pod: Pod, state: NodeState) -> int:
    limits = [
        state.free_cpu // pod.cpu if pod.cpu else 1,
        state.free_memory // pod.memory_gib if pod.memory_gib else 1,
        state.free_gpus // pod.gpus if pod.gpus else 1,
    ]
    return max(int(min(limits)), 1)
