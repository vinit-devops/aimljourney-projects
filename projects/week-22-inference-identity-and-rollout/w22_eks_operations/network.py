"""Decide whether one pod may open a connection, following Kubernetes NetworkPolicy rules."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Selector(Manifest):
    """An empty selector matches everything, which is the Kubernetes rule."""

    matchLabels: dict[str, str] = {}

    def matches(self, labels: Mapping[str, str]) -> bool:
        return all(labels.get(key) == value for key, value in self.matchLabels.items())


class IpBlock(Manifest):
    cidr: str
    excluded: tuple[str, ...] = Field(default=(), alias="except")


class Peer(Manifest):
    podSelector: Selector | None = None
    namespaceSelector: Selector | None = None
    ipBlock: IpBlock | None = None


class Port(Manifest):
    port: int
    protocol: Literal["TCP", "UDP"] = "TCP"


class Rule(Manifest):
    """`peers` stands for `from` in ingress rules and `to` in egress rules."""

    peers: tuple[Peer, ...] = ()
    ports: tuple[Port, ...] = ()


class NetworkPolicy(Manifest):
    name: str
    namespace: str
    podSelector: Selector
    policyTypes: tuple[Literal["Ingress", "Egress"], ...]
    ingress: tuple[Rule, ...] = ()
    egress: tuple[Rule, ...] = ()


@dataclass(frozen=True)
class PodEnd:
    namespace: str
    labels: Mapping[str, str]


@dataclass(frozen=True)
class Address:
    ip: str


End = PodEnd | Address


def _peer_matches(peer: Peer, end: End, own_namespace: str) -> bool:
    if isinstance(end, Address):
        if peer.ipBlock is None:
            return False
        ip = ip_address(end.ip)
        inside = ip in ip_network(peer.ipBlock.cidr)
        return inside and not any(ip in ip_network(n) for n in peer.ipBlock.excluded)
    if peer.ipBlock is not None:
        return False
    # Without a namespace selector, a pod selector only reaches the policy's own namespace.
    if peer.namespaceSelector is None:
        in_namespace = end.namespace == own_namespace
    else:
        in_namespace = peer.namespaceSelector.matches(
            {"kubernetes.io/metadata.name": end.namespace}
        )
    return in_namespace and (peer.podSelector or Selector()).matches(end.labels)


def _direction_allows(
    policies: Sequence[NetworkPolicy],
    subject: End,
    other: End,
    port: Port,
    direction: Literal["Ingress", "Egress"],
) -> tuple[bool, str]:
    if isinstance(subject, Address):
        return True, "outside the cluster"
    selecting = [
        p
        for p in policies
        if p.namespace == subject.namespace
        and direction in p.policyTypes
        and p.podSelector.matches(subject.labels)
    ]
    if not selecting:
        return True, f"no {direction.lower()} policy selects the pod, so everything is allowed"
    for policy in selecting:
        for rule in policy.ingress if direction == "Ingress" else policy.egress:
            peer_ok = not rule.peers or any(
                _peer_matches(p, other, policy.namespace) for p in rule.peers
            )
            if peer_ok and (not rule.ports or port in rule.ports):
                return True, f"{direction.lower()} allowed by {policy.name}"
    names = ", ".join(p.name for p in selecting)
    return False, f"{direction.lower()} blocked: no rule in {names} matches"


def reachable(
    policies: Sequence[NetworkPolicy], source: End, target: End, port: Port
) -> tuple[bool, str]:
    """Both sides must agree: the source's egress and the target's ingress."""
    leaving, why = _direction_allows(policies, source, target, port, "Egress")
    if not leaving:
        return False, why
    entering, reason = _direction_allows(policies, target, source, port, "Ingress")
    return entering, reason if isinstance(target, PodEnd) else why
