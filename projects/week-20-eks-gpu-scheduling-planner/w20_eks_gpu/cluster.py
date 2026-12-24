"""Nodes, pods and instance types, validated when they are loaded."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Compute = Literal["auto", "karpenter"]
Devices = Literal["plugin", "dra"]
Count = Annotated[int, Field(ge=0)]
Amount = Annotated[float, Field(ge=0)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Taint(Strict):
    key: str
    value: str = ""
    effect: Literal["NoSchedule", "NoExecute"] = "NoSchedule"


class Toleration(Strict):
    key: str = ""
    operator: Literal["Exists", "Equal"] = "Equal"
    value: str = ""
    effect: str = ""

    def covers(self, taint: Taint) -> bool:
        if self.effect and self.effect != taint.effect:
            return False
        if not self.key:
            return self.operator == "Exists"  # an empty key with Exists tolerates everything
        return self.key == taint.key and (self.operator == "Exists" or self.value == taint.value)


class Node(Strict):
    """What a node can still give to pods, before any of the planned pods are placed."""

    name: str
    zone: str
    cpu: Amount
    memory_gib: Amount
    gpus: Count = 0
    gpu_name: str | None = None
    gpu_memory_gib: Amount = 0
    devices: Devices = "plugin"
    taints: tuple[Taint, ...] = ()
    extra_labels: dict[str, str] = {}

    @property
    def labels(self) -> dict[str, str]:
        labels = {"topology.kubernetes.io/zone": self.zone, **self.extra_labels}
        if self.gpu_name:
            labels["gpu-name"] = self.gpu_name
        return labels


class Pod(Strict):
    name: str
    app: str = ""
    cpu: Amount
    memory_gib: Amount
    gpus: Count = 0
    tolerations: tuple[Toleration, ...] = ()
    node_selector: dict[str, str] = {}
    # True asks for GPUs through a ResourceClaim (DRA) instead of counting nvidia.com/gpu.
    claim: bool = False
    # Only a claim can express this. The device plugin publishes a count and nothing else.
    min_gpu_memory_gib: Amount = 0
    zone_max_skew: Annotated[int, Field(ge=1)] | None = None


class InstanceType(Strict):
    name: str
    cpu: Amount
    memory_gib: Amount
    gpus: Count
    gpu_name: str
    gpu_memory_gib: Amount
    hour_price: Amount


def load_nodes(path: Path = FIXTURES / "cluster.json") -> list[Node]:
    return TypeAdapter(list[Node]).validate_json(path.read_text())


def load_pods(path: Path = FIXTURES / "pods.json") -> list[Pod]:
    return TypeAdapter(list[Pod]).validate_json(path.read_text())


def load_instance_types() -> list[InstanceType]:
    data = json.loads((FIXTURES / "instance-types.json").read_text())
    return TypeAdapter(list[InstanceType]).validate_python(data["types"])
