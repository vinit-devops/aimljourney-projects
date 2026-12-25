"""The control plane: decides, and hands out short passes. Shaped like OAuth token exchange.

RFC 8693 names the parts used here: a subject token (for whom), an actor token (by whom), an
audience and a scope. It is called in process to keep the project small. A real one is an HTTPS
endpoint that authenticates its clients.
"""

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .tokens import ISSUER, Claims, Denied, KeyRing, Secret, fingerprint

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CONTROL = "control-plane"
PASS_SECONDS = 60
SESSION_SECONDS = 3600


@dataclass(frozen=True)
class Decision:
    allowed: bool
    subject: str
    chain: tuple[str, ...]  # the newest actor first
    action: str
    reason: str


def attenuate(requested: str, held: str, allowed: list[str]) -> str:
    """A pass may only get weaker: within what the person has and what the agent may use."""
    if requested not in held.split() or requested not in allowed:
        raise Denied("invalid_scope", f"{requested} is more than was granted")
    return requested


def check_switch(disabled: set[str], chain: tuple[str, ...]) -> None:
    if stopped := disabled.intersection(chain):
        raise Denied("access_denied", f"{min(stopped)} is switched off")


def check_amount(arguments: dict[str, Any], limit: int) -> None:
    cents = arguments.get("cents", 0)
    if type(cents) is not int:  # a string or True must not slip past the comparison
        raise Denied("invalid_request", "cents must be a whole number")
    if cents > limit:
        raise Denied("approval_required", "a person has to approve this amount")


def actors(claims: Claims) -> tuple[str, ...]:
    chain, actor = [], claims.get("act")
    while actor:
        chain.append(actor["sub"])
        actor = actor.get("act")
    return tuple(chain)


@dataclass
class ControlPlane:
    clock: Callable[[], float]
    keys: KeyRing = field(default_factory=KeyRing)
    disabled: set[str] = field(default_factory=set)
    log: list[Decision] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.policy = json.loads((FIXTURES / "policy.json").read_text())
        # The overlap covers the longest token, so rotation never logs anybody out.
        self.keys.rotate(self.clock(), SESSION_SECONDS)

    def _sign(self, seconds: float, **claims: Any) -> Secret:  # noqa: ANN401
        base = {"iss": ISSUER, "exp": self.clock() + seconds, "jti": secrets.token_hex(8)}
        return Secret(self.keys.sign(base | claims))

    def sign_in(self, user: str, tenant: str, scope: str) -> Secret:
        """Stands in for a real login with an identity provider."""
        return self._sign(
            SESSION_SECONDS, aud=CONTROL, sub=user, tenant=tenant, scope=scope, kind="user"
        )

    def register(self, agent: str) -> Secret:
        """Stands in for a workload identity. An agent is never a user, and the kind says so."""
        return self._sign(SESSION_SECONDS, aud=CONTROL, sub=agent, kind="agent")

    def exchange(
        self,
        subject: Secret,
        actor: Secret,
        audience: str,
        scope: str,
        action: str,
        arguments: dict[str, Any],
    ) -> Secret:
        now, who, chain = self.clock(), "unknown", ()
        try:
            agent = self.keys.verify(actor.reveal(), CONTROL, now)
            if agent.get("kind") != "agent":
                raise Denied("invalid_client", "the actor is not an agent")
            # A service may pass on only what was issued to that same service.
            source = CONTROL if self._issued_for_us(subject, now) else agent["sub"]
            person = self.keys.verify(subject.reveal(), source, now)
            who, chain = person["sub"], (agent["sub"], *actors(person))
            check_switch(self.disabled, chain)
            allowed = self.policy["agents"].get(agent["sub"], {}).get(audience, [])
            granted = attenuate(scope, person["scope"], allowed)
            check_amount(arguments, self.policy["approval_over_cents"])
        except Denied as exc:
            self.log.append(Decision(False, who, chain, action, str(exc)))
            raise
        self.log.append(Decision(True, who, chain, action, granted))
        act: dict[str, Any] = {"sub": agent["sub"]}
        if "act" in person:
            act["act"] = person["act"]
        return self._sign(
            min(PASS_SECONDS, person["exp"] - now),
            aud=audience,
            sub=who,
            tenant=person["tenant"],
            scope=granted,
            act=act,
            bind=fingerprint(action, arguments),
        )

    def _issued_for_us(self, token: Secret, now: float) -> bool:
        try:
            return bool(self.keys.verify(token.reveal(), CONTROL, now))
        except Denied:
            return False
