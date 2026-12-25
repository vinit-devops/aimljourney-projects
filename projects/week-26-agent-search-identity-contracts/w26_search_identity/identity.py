"""A test identity provider with the on-behalf-of exchange. It stands in for Entra ID."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from .tokens import Expected, Rejected, app_only, sign, validate

OBO_GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
SEARCH_AUDIENCE = "https://search.azure.com"
LIFETIME = 3600


def made_up_id(name: str) -> str:
    """A stable made-up GUID, because Entra identifies everything by GUID."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{name}.example.com"))


TENANT = made_up_id("tenant")
AGENT_API = made_up_id("agent-api")  # in v2 tokens the audience is the API's client id


@dataclass
class IdentityProvider:
    """Issues tokens for one tenant.

    One key signs the tokens for every audience, as it does for a real tenant. So a token meant
    for another service has a perfectly good signature, and only the audience check stops it.
    """

    now: float = 1_000_000
    tenant: str = TENANT
    secret: bytes = b"test-only tenant signing key"

    @property
    def issuer(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant}/v2.0"

    def expected(self, audience: str) -> Expected:
        return Expected(self.issuer, self.tenant, audience, self.secret)

    def issue(self, audience: str, subject: str, **claims: object) -> str:
        body = {
            "iss": self.issuer,
            "tid": self.tenant,
            "aud": audience,
            "oid": made_up_id(subject),
            "nbf": self.now,
            "exp": self.now + LIFETIME,
            "ver": "2.0",
        }
        return sign(body | claims, self.secret)

    def token_endpoint(self, form: Mapping[str, str]) -> dict[str, object]:
        """The on-behalf-of request of the v2.0 token endpoint, reduced to its checks.

        The incoming token must have been issued for the service that asks. Otherwise any
        service could trade any token it happened to see.
        """
        if form.get("grant_type") != OBO_GRANT or form.get("requested_token_use") != "on_behalf_of":
            raise Rejected("unsupported grant")
        middle = form["client_id"]
        if form.get("client_secret") != f"test secret of {middle}":
            raise Rejected("unknown client")
        claims = validate(form["assertion"], self.expected(middle), self.now)
        if app_only(claims):
            raise Rejected("on-behalf-of needs a user, this token belongs to a program")
        audience = form["scope"].removesuffix("/.default")
        if audience != SEARCH_AUDIENCE:
            raise Rejected(f"no permission granted for {audience}")
        copied = {k: claims[k] for k in ("oid", "groups") if k in claims}
        body = {"azp": middle, "scp": "user_impersonation", **copied}
        token = self.issue(audience, "unused", **body)
        return {"token_type": "Bearer", "expires_in": LIFETIME, "access_token": token}


def obo_form(client_id: str, assertion: str) -> dict[str, str]:
    return {
        "grant_type": OBO_GRANT,
        "requested_token_use": "on_behalf_of",
        "client_id": client_id,
        "client_secret": f"test secret of {client_id}",
        "assertion": assertion,
        "scope": f"{SEARCH_AUDIENCE}/.default",
    }
