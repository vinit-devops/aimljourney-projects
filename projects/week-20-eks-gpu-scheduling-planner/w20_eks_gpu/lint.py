"""Check a GPU Deployment for mistakes that would be unsafe, stuck in Pending or fragile."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .manifest import GPU_RESOURCE, Manifest, find

SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|API_?KEY)", re.I)


@dataclass(frozen=True)
class Finding:
    area: str
    where: str
    message: str


def lint(bundle: Manifest) -> list[Finding]:
    deployments = find(bundle, "Deployment")
    if not deployments:
        raise ValueError("no Deployment in this file")
    findings = []
    for deployment in deployments:
        spec = deployment["spec"]["template"]["spec"]
        name = deployment["metadata"]["name"]
        findings += [Finding("security", name, m) for m in _pod_security(spec)]
        findings += [Finding("operations", name, m) for m in _operations(deployment, bundle)]
        for container in spec["containers"]:
            where = f"{name}/{container['name']}"
            findings += [
                Finding("security", where, m) for m in _container_security(container, spec)
            ]
            findings += [Finding("gpu", where, m) for m in _gpu(container, spec)]
    return findings


def _pod_security(spec: Manifest) -> Iterator[str]:
    if spec.get("automountServiceAccountToken") is not False:
        yield "a Kubernetes API token is mounted, and a model server does not need one"
    for key in ("hostNetwork", "hostPID", "hostIPC"):
        if spec.get(key):
            yield f"{key} shares the node's namespace with the pod"
    for volume in spec.get("volumes", []):
        if "hostPath" in volume:
            yield f"volume {volume['name']} mounts a path of the node"


def _container_security(container: Manifest, spec: Manifest) -> Iterator[str]:
    own: dict[str, Any] = container.get("securityContext", {})
    # Container settings override pod settings, so the effective value is what counts.
    merged = {**spec.get("securityContext", {}), **own}
    if own.get("privileged"):
        yield "privileged gives the container the node's devices and kernel powers"
    if not merged.get("runAsNonRoot"):
        yield "may run as root"
    if own.get("allowPrivilegeEscalation") is not False:
        yield "may gain more privileges than its parent process"
    if not own.get("readOnlyRootFilesystem"):
        yield "can change its own files at run time"
    if "ALL" not in own.get("capabilities", {}).get("drop", []):
        yield "keeps Linux capabilities it does not need"
    if merged.get("seccompProfile", {}).get("type") not in ("RuntimeDefault", "Localhost"):
        yield "has no seccomp profile, so every system call is allowed"
    for variable in container.get("env", []):
        if "value" in variable and SECRET_NAME.search(variable["name"]):
            yield f"{variable['name']} is written into the manifest instead of a Secret"


def _gpu(container: Manifest, spec: Manifest) -> Iterator[str]:
    resources = container.get("resources", {})
    limit = resources.get("limits", {}).get(GPU_RESOURCE)
    request = resources.get("requests", {}).get(GPU_RESOURCE)
    claims = {c["name"] for c in resources.get("claims", [])}
    if limit is None and not claims:
        yield "asks for no GPU, so it can land on a node without one"
    if limit is None and request is not None:
        yield "requests a GPU without a limit, which Kubernetes rejects"
    if limit is not None and request is not None and int(limit) != int(request):
        yield "GPU request and limit differ, which Kubernetes rejects"
    if limit is not None and claims:
        yield "asks for GPUs by count and by claim, so it would get both"
    if missing := claims - {c["name"] for c in spec.get("resourceClaims", [])}:
        yield f"uses undeclared claims: {', '.join(sorted(missing))}"
    if not any(t.get("key") in (GPU_RESOURCE, None) for t in spec.get("tolerations", [])):
        yield "does not tolerate the nvidia.com/gpu taint, so tainted GPU nodes refuse it"
    parallel = _argument(container, "--tensor-parallel-size")
    if limit is not None and parallel is not None and int(parallel) != int(limit):
        yield f"vLLM expects {parallel} GPUs but the container gets {limit}"


def _argument(container: Manifest, name: str) -> str | None:
    words = [w for a in container.get("args", []) for w in str(a).split("=", 1)]
    return words[words.index(name) + 1] if name in words[:-1] else None


def _operations(deployment: Manifest, bundle: Manifest) -> Iterator[str]:
    spec = deployment["spec"]["template"]["spec"]
    labels = deployment["spec"]["template"]["metadata"].get("labels", {})
    replicas = deployment["spec"].get("replicas", 1)
    if replicas < 2:
        yield "has one replica, so every node update is an outage"
    for container in spec["containers"]:
        if not re.search(r"@sha256:[0-9a-f]{64}$", container["image"]):
            yield f"image {container['image']} is not pinned by digest"
        if "startupProbe" not in container:
            yield "has no startup probe for a server that loads weights for minutes"
    budgets = [
        b["spec"]
        for b in find(bundle, "PodDisruptionBudget")
        if b["spec"]["selector"]["matchLabels"].items() <= labels.items()
    ]
    if not budgets:
        yield "has no PodDisruptionBudget in this file"
    for budget in budgets:
        if budget.get("maxUnavailable") == 0 or budget.get("minAvailable", 0) in (replicas, "100%"):
            yield "has a disruption budget that never lets a node drain"
