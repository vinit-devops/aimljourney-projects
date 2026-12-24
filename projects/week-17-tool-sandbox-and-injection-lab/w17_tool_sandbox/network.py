"""Outgoing requests: exact host names, public addresses only, and one DNS answer per request."""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urljoin, urlsplit

from .contracts import Denied, HostRule, Policy

Resolver = Callable[[str], list[str]]


@dataclass(frozen=True)
class Request:
    method: str
    host: str
    path: str
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Response:
    status: int
    body: str = ""
    location: str = ""


class Transport(Protocol):
    def send(self, address: str, request: Request) -> Response:
        """Connect to exactly this address. A real one also checks the certificate for host."""
        ...


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 is loopback in disguise
    return ip.is_global and not ip.is_multicast


class Egress:
    def __init__(
        self, policy: Policy, resolve: Resolver, transport: Transport, pin: bool = True
    ) -> None:
        self.policy = policy
        self.resolve = resolve
        self.transport = transport
        self.pin = pin

    def check_url(self, url: str) -> tuple[HostRule, str]:
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as exc:
            raise Denied("egress", "the address can't be parsed") from exc
        if parts.scheme != "https" or port not in (None, 443):
            raise Denied("egress", "only https on the standard port is allowed")
        if parts.username is not None or parts.password is not None:
            raise Denied("egress", "the address contains a user name")
        rule = self.policy.host(parts.hostname or "")
        if rule is None:
            raise Denied("egress", f"{parts.hostname} is not on the allowlist")
        return rule, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")

    def address_for(self, host: str) -> str:
        answers = self.resolve(host)
        # Every answer must be public. Otherwise an attacker mixes one good address in.
        if not answers or not all(is_public(a) for a in answers):
            raise Denied("egress", f"{host} resolves to an internal address")
        if self.pin:
            return answers[0]
        return self.resolve(host)[0]  # the bug: the second answer may differ from the first

    def send(
        self, method: str, url: str, body: str, headers_for: Callable[[HostRule], dict[str, str]]
    ) -> Response:
        for _ in range(self.policy.max_redirects + 1):
            rule, path = self.check_url(url)
            address = self.address_for(rule.name)
            # Headers are built again for each host, so a redirect can't carry a token away.
            request = Request(method, rule.name, path, body, headers_for(rule))
            response = self.transport.send(address, request)
            if not response.location:
                return response
            url, method, body = urljoin(url, response.location), "GET", ""
        raise Denied("egress", "too many redirects")
