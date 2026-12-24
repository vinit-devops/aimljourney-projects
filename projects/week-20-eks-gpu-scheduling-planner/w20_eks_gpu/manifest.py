"""Generate a vLLM Deployment as JSON, which kubectl accepts, and read pods back out of it."""

import math
import re
from typing import Any

from .cluster import Compute, Devices, InstanceType, Pod, Strict, Toleration
from .provision import GPU_LABEL

Manifest = dict[str, Any]
CLAIM = "gpu"
GPU_RESOURCE = "nvidia.com/gpu"
# All zeros on purpose: kubectl would accept it, but no image can be pulled until you replace it.
IMAGE = "registry.example.com/vllm-openai@sha256:" + "0" * 64
UNITS = {"Ki": 1 / 1024**2, "Mi": 1 / 1024, "Gi": 1.0, "Ti": 1024.0, "": 1 / 1024**3}


class Model(Strict):
    name: str = "support-chat"
    weights_gib: float = 16
    cache_gib: float = 14
    gpus: int = 1
    memory_share: float = 0.9  # passed to vLLM as --gpu-memory-utilization

    @property
    def gib_per_gpu(self) -> int:
        """Card size needed. Assumes weights and cache split evenly, which is optimistic."""
        return math.ceil((self.weights_gib + self.cache_gib) / self.gpus / self.memory_share)


def smallest_gpu(model: Model, types: list[InstanceType]) -> str:
    fitting = [t for t in types if t.gpu_memory_gib >= model.gib_per_gpu]
    if not fitting:
        raise ValueError(f"no listed GPU has {model.gib_per_gpu} GiB; split the model over more")
    return min(fitting, key=lambda t: (t.gpu_memory_gib, t.name)).gpu_name


def build(
    model: Model, gpu_name: str, *, compute: Compute, devices: Devices, replicas: int = 2
) -> Manifest:
    labels = {"app": model.name}
    resources: Manifest = {
        "requests": {"cpu": "4", "memory": "24Gi"},
        "limits": {"memory": "24Gi"},
    }
    pod: Manifest = {
        "automountServiceAccountToken": False,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 10001,
            "fsGroup": 10001,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "tolerations": [{"key": GPU_RESOURCE, "operator": "Exists", "effect": "NoSchedule"}],
        "topologySpreadConstraints": [
            {
                "maxSkew": 1,
                "topologyKey": "topology.kubernetes.io/zone",
                "whenUnsatisfiable": "DoNotSchedule",
                "labelSelector": {"matchLabels": labels},
            }
        ],
        "containers": [
            {
                "name": "server",
                "image": IMAGE,
                "command": ["vllm", "serve", "/models/current"],
                "args": [
                    f"--served-model-name={model.name}",
                    f"--tensor-parallel-size={model.gpus}",
                    f"--gpu-memory-utilization={model.memory_share}",
                ],
                "env": [{"name": "HOME", "value": "/tmp"}],  # noqa: S108 - a path in the pod
                "ports": [{"name": "http", "containerPort": 8000}],
                # Loading weights takes minutes. Only the startup probe may be that patient.
                "startupProbe": _probe(period=10, failures=90),
                "readinessProbe": _probe(period=5, failures=3),
                "livenessProbe": _probe(period=20, failures=5),
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": resources,
                "volumeMounts": [
                    {"name": "models", "mountPath": "/models", "readOnly": True},
                    {"name": "tmp", "mountPath": "/tmp"},  # noqa: S108 - a path in the pod
                    {"name": "shm", "mountPath": "/dev/shm"},  # noqa: S108 - a path in the pod
                ],
            }
        ],
        "volumes": [
            {"name": "models", "persistentVolumeClaim": {"claimName": "model-weights"}},
            {"name": "tmp", "emptyDir": {}},
            {"name": "shm", "emptyDir": {"medium": "Memory", "sizeLimit": "2Gi"}},
        ],
    }
    items: list[Manifest] = []
    if devices == "plugin":
        resources["requests"][GPU_RESOURCE] = model.gpus
        resources["limits"][GPU_RESOURCE] = model.gpus
        pod["nodeSelector"] = {GPU_LABEL[compute]: gpu_name}
    else:
        resources["claims"] = [{"name": CLAIM}]
        pod["resourceClaims"] = [{"name": CLAIM, "resourceClaimTemplateName": f"{model.name}-gpu"}]
        items.append(_claim_template(model))
        if compute == "auto":
            items.insert(0, _device_class())
    metadata = {"name": model.name, "labels": labels}
    items += [
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": metadata,
            "spec": {
                "replicas": replicas,
                "selector": {"matchLabels": labels},
                "template": {"metadata": {"labels": labels}, "spec": pod},
            },
        },
        {
            "apiVersion": "policy/v1",
            "kind": "PodDisruptionBudget",
            "metadata": metadata,
            "spec": {"maxUnavailable": 1, "selector": {"matchLabels": labels}},
        },
    ]
    return {"apiVersion": "v1", "kind": "List", "items": items}


def _probe(period: int, failures: int) -> Manifest:
    return {
        "httpGet": {"path": "/health", "port": "http"},
        "periodSeconds": period,
        "failureThreshold": failures,
    }


def _device_class() -> Manifest:
    """Auto Mode runs the driver but leaves this object to you. A Helm install creates it."""
    kind = "device.attributes['gpu.nvidia.com'].type == 'gpu'"
    expression = f"device.driver == 'gpu.nvidia.com' && {kind}"
    return {
        "apiVersion": "resource.k8s.io/v1",
        "kind": "DeviceClass",
        "metadata": {"name": "gpu.nvidia.com"},
        "spec": {"selectors": [{"cel": {"expression": expression}}]},
    }


def _claim_template(model: Model) -> Manifest:
    memory = "device.capacity['gpu.nvidia.com'].memory"
    expression = f"{memory}.compareTo(quantity('{model.gib_per_gpu}Gi')) >= 0"
    request = {
        "name": CLAIM,
        "exactly": {
            "deviceClassName": "gpu.nvidia.com",
            "count": model.gpus,
            "selectors": [{"cel": {"expression": expression}}],
        },
    }
    return {
        "apiVersion": "resource.k8s.io/v1",
        "kind": "ResourceClaimTemplate",
        "metadata": {"name": f"{model.name}-gpu"},
        "spec": {"spec": {"devices": {"requests": [request]}}},
    }


def cpu_quantity(value: str | float) -> float:
    text = str(value)
    return float(text[:-1]) / 1000 if text.endswith("m") else float(text)


def memory_gib(value: str | float) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(Ki|Mi|Gi|Ti|)", str(value))
    if not match:
        raise ValueError(f"unsupported memory quantity {value!r}; use Ki, Mi, Gi or Ti")
    return float(match[1]) * UNITS[match[2]]


def find(bundle: Manifest, kind: str) -> list[Manifest]:
    items = bundle["items"] if bundle.get("kind") == "List" else [bundle]
    return [item for item in items if item.get("kind") == kind]


def pods_from(bundle: Manifest) -> list[Pod]:
    """What the scheduler will see. Reading the JSON back catches mistakes in the generator."""
    pods = []
    templates = {t["metadata"]["name"]: t for t in find(bundle, "ResourceClaimTemplate")}
    for deployment in find(bundle, "Deployment"):
        template = deployment["spec"]["template"]
        spec = template["spec"]
        requests = [c.get("resources", {}).get("requests", {}) for c in spec["containers"]]
        limits = [c.get("resources", {}).get("limits", {}) for c in spec["containers"]]
        claimed, minimum = 0, 0.0
        for claim in spec.get("resourceClaims", []):
            source = templates[claim["resourceClaimTemplateName"]]
            for request in source["spec"]["spec"]["devices"]["requests"]:
                claimed += request["exactly"].get("count", 1)
                found = re.search(r"quantity\('(\w+)'\)", str(request["exactly"]))
                minimum = max(minimum, memory_gib(found[1])) if found else minimum
        zones = [
            rule["maxSkew"]
            for rule in spec.get("topologySpreadConstraints", [])
            if rule["topologyKey"].endswith("/zone")
            and rule["whenUnsatisfiable"] == "DoNotSchedule"
        ]
        base = Pod(
            name="pod",
            app=template["metadata"]["labels"].get("app", ""),
            cpu=sum(cpu_quantity(r.get("cpu", 0)) for r in requests),
            memory_gib=sum(memory_gib(r.get("memory", 0)) for r in requests),
            gpus=claimed or sum(int(r.get(GPU_RESOURCE, 0)) for r in limits),
            claim=claimed > 0,
            min_gpu_memory_gib=minimum,
            tolerations=tuple(Toleration(**t) for t in spec.get("tolerations", [])),
            node_selector=spec.get("nodeSelector", {}),
            zone_max_skew=min(zones, default=None),
        )
        name = deployment["metadata"]["name"]
        replicas = deployment["spec"].get("replicas", 1)
        pods += [base.model_copy(update={"name": f"{name}-{n + 1}"}) for n in range(replicas)]
    return pods
