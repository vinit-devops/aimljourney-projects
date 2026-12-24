"""Follow a pod's request for a model file through every step that can stop it."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, TypeAdapter, model_validator

from .iam import Policy, Request, evaluate
from .network import Address, NetworkPolicy, PodEnd, Port, reachable

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
# EKS runs the Pod Identity agent on each node at this link-local address.
AGENT = Address("169.254.170.23")
STORAGE = Address("10.0.5.10")  # invented private endpoint for the object store


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Association(Config):
    """Pod Identity ties one namespace and service account in a cluster to one IAM role."""

    namespace: str
    service_account: str
    role: str


class Account(Config):
    cluster: str
    associations: tuple[Association, ...]
    role_policies: dict[str, Policy]
    bucket_policy: Policy
    network_policies: tuple[NetworkPolicy, ...]

    @model_validator(mode="after")
    def references_exist(self) -> Self:
        if any(s.Principal is None for s in self.bucket_policy.Statement):
            raise ValueError("every bucket policy statement needs a Principal")
        if missing := {a.role for a in self.associations} - set(self.role_policies):
            raise ValueError(f"associations name unknown roles: {sorted(missing)}")
        return self


class AccessCase(Config):
    """One question about access, with the answer the platform team intends."""

    id: str
    namespace: str
    service_account: str
    labels: dict[str, str]
    action: str
    resource: str
    list_prefix: str | None = None
    intended: bool
    stops_at: str


@dataclass(frozen=True)
class Step:
    name: str
    passed: bool
    reason: str


def session_context(account: Account, case: AccessCase) -> dict[str, str]:
    """The session tags EKS Pod Identity attaches, plus the request's own keys."""
    tags = {
        "eks-cluster-name": account.cluster,
        "kubernetes-namespace": case.namespace,
        "kubernetes-service-account": case.service_account,
    }
    context = {f"aws:PrincipalTag/{key}": value for key, value in tags.items()}
    if case.list_prefix is not None:
        context["s3:prefix"] = case.list_prefix
    return context


def trace(account: Account, case: AccessCase) -> list[Step]:
    """Run the steps in the order a real pod meets them and stop at the first failure."""
    pod = PodEnd(case.namespace, case.labels)
    policies: Sequence[NetworkPolicy] = account.network_policies
    steps: list[Step] = []

    def record(name: str, outcome: tuple[bool, str]) -> bool:
        steps.append(Step(name, *outcome))
        return outcome[0]

    role = next(
        (
            a.role
            for a in account.associations
            if (a.namespace, a.service_account) == (case.namespace, case.service_account)
        ),
        None,
    )
    if not record("identity", (role is not None, f"role {role}" if role else "no association")):
        return steps
    if not record("agent", reachable(policies, pod, AGENT, Port(port=80))):
        return steps
    if not record("storage", reachable(policies, pod, STORAGE, Port(port=443))):
        return steps
    request = Request(
        principal=f"arn:aws:iam::111122223333:role/{role}",
        action=case.action,
        resource=case.resource,
        context=session_context(account, case),
    )
    verdict = evaluate(request, [account.role_policies[str(role)], account.bucket_policy])
    record("permission", (verdict.allowed, verdict.reason))
    return steps


def load_account(path: Path = FIXTURES / "account.json") -> Account:
    return Account.model_validate_json(path.read_text())


def load_cases(path: Path = FIXTURES / "access_cases.json") -> list[AccessCase]:
    return TypeAdapter(list[AccessCase]).validate_json(path.read_text())
