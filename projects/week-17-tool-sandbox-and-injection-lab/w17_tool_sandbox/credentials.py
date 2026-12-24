"""Short-lived tokens, made by the broker and never shown to the agent.

HMAC keeps the example small: the same key signs and verifies. With real services use
asymmetric signatures, so that a service can check a token but not create one.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Callable

from .contracts import Denied, Session

Clock = Callable[[], int]


class TokenIssuer:
    def __init__(self, key: bytes, clock: Clock, seconds: int) -> None:
        self._key = key
        self._clock = clock
        self._seconds = seconds

    def _sign(self, body: str) -> str:
        return hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()

    def issue(self, session: Session, audience: str, scope: str) -> str:
        """One token, for one service, one scope and one tenant, valid for about a minute."""
        if scope not in session.scopes:
            raise Denied("credentials", f"{session.user} hasn't allowed '{scope}'")
        claims = {
            "sub": session.user,
            "act": "agent",  # the agent acts for the user, and the record says so
            "tenant": session.tenant,
            "aud": audience,
            "scope": scope,
            "exp": self._clock() + self._seconds,
        }
        body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode()).decode()
        return f"tok.{body}.{self._sign(body)}"

    def verify(self, token: str, audience: str, scope: str, tenant: str) -> dict[str, str | int]:
        """The service's side of the deal. It checks everything again."""
        prefix, _, rest = token.partition(".")
        body, _, signature = rest.rpartition(".")
        if prefix != "tok" or not hmac.compare_digest(signature, self._sign(body)):
            raise Denied("credentials", "bad signature")
        claims: dict[str, str | int] = json.loads(base64.urlsafe_b64decode(body))
        if int(claims["exp"]) <= self._clock():
            raise Denied("credentials", "the token has expired")
        for name, expected in (("aud", audience), ("scope", scope), ("tenant", tenant)):
            if claims[name] != expected:
                raise Denied("credentials", f"wrong {name} in the token")
        return claims
