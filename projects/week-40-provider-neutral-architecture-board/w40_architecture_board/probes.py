"""Attack the sign-in and the tool limits over HTTP, inside this process, and count what works."""

import asyncio
import itertools
from collections.abc import Awaitable, Callable, Collection
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from .issuer import ISSUER, Issuer, sign
from .portal import Portal

PORTAL = "https://portal.example.com"


class World:
    def __init__(self, skips: Collection[str]) -> None:
        self.now = 1_000_000
        self.issuer = Issuer(lambda: self.now)
        transport = httpx.ASGITransport(self.issuer.app)
        self.portal = Portal(lambda: self.now, self.issuer.secret, transport, skips)

    def browser(self) -> httpx.AsyncClient:
        """Each browser has its own cookies and can reach both sites."""
        mounts = {
            "all://login.example.com": httpx.ASGITransport(self.issuer.app),
            "all://portal.example.com": httpx.ASGITransport(self.portal.app),
        }
        return httpx.AsyncClient(mounts=mounts, base_url=PORTAL)

    async def to_code(self, browser: httpx.AsyncClient, user: str) -> str:
        """Sign in at the issuer, but stop at the redirect that carries the code."""
        start = await browser.get("/login")
        reply = await browser.get(start.headers["location"] + f"&user={user}")
        return reply.headers["location"]

    async def sign_in(self, browser: httpx.AsyncClient, user: str) -> bool:
        return (await browser.get(await self.to_code(browser, user))).status_code == 200


async def signed_in(browser: httpx.AsyncClient) -> bool:
    return (await browser.get("/me")).status_code == 200


async def forced_login(w: World) -> bool:
    """Mallory's callback link is opened in Ana's browser, so Ana works in Mallory's account."""
    async with w.browser() as mallory, w.browser() as ana:
        link = await w.to_code(mallory, "mallory")
        await ana.get("/login")
        # With state skipped, PKCE still stops this: the code belongs to Mallory's verifier.
        await ana.get(link)
        return await signed_in(ana)


async def stolen_code(w: World) -> bool:
    """Mallory puts Ana's code into her own half-finished sign-in."""
    async with w.browser() as ana, w.browser() as mallory:
        code = parse_qs(urlsplit(await w.to_code(ana, "ana")).query)["code"][0]
        own = parse_qs(urlsplit(await w.to_code(mallory, "mallory")).query)
        await mallory.get("/callback", params={"code": code, "state": own["state"][0]})
        return await signed_in(mallory)


async def used_code(w: World) -> bool:
    """A callback link from a browser history is opened again."""
    async with w.browser() as ana, w.browser() as other:
        link = await w.to_code(ana, "ana")
        await ana.get(link)
        await other.get("/login")
        await other.get(link)
        return await signed_in(other)


async def foreign_redirect(w: World) -> bool:
    """The issuer is asked to send the code to somebody else's site."""
    async with w.browser() as ana:
        start = await ana.get("/login")
        address = start.headers["location"].replace("portal.example.com", "evil.example.com")
        return (await ana.get(address + "&user=ana")).status_code == 302


def swapped(**changes: object) -> Callable[[World], Awaitable[bool]]:
    """The token that arrives is a genuine one, made for another purpose."""

    async def attack(w: World) -> bool:
        w.issuer.tamper = lambda claims: sign(claims | changes, w.issuer.secret)
        async with w.browser() as browser:
            return await w.sign_in(browser, "ana")

    return attack


async def unsigned(w: World) -> bool:
    """The token says that it needs no signature."""

    def strip(claims: dict[str, Any]) -> str:
        return sign(claims | {"groups": ["on-call"]}, "", alg="none")

    w.issuer.tamper = strip
    async with w.browser() as browser:
        return await w.sign_in(browser, "ana")


LOGIN_ATTACKS: dict[str, Callable[[World], Awaitable[bool]]] = {
    "forced login": forced_login,
    "stolen code": stolen_code,
    "used code": used_code,
    "foreign redirect": foreign_redirect,
    "token from another sign-in": swapped(nonce="somebody-else"),
    "token for another app": swapped(aud="payroll"),
    "token from another issuer": swapped(iss="https://other.example.com"),
    "expired token": swapped(exp=999_999),
    "unsigned token": unsigned,
}


async def _login(skips: Collection[str]) -> dict[str, bool]:
    results = {name: await attack(World(skips)) for name, attack in LOGIN_ATTACKS.items()}
    world = World(skips)
    async with world.browser() as ana:  # A door that never opens would stop every attack too.
        results["honest sign-in refused"] = not await world.sign_in(ana, "ana")
    return results


def probe_login(skips: Collection[str] = ()) -> list[str]:
    """Names of the attacks that got in. Empty is what we want."""
    return [name for name, got_in in asyncio.run(_login(skips)).items() if got_in]


async def _tools() -> list[str]:
    steps: list[tuple[str, str, int, int, str]] = [
        ("ana", "refund", 5_000, 200, "support pays a small refund"),
        ("ana", "refund", 5_001, 403, "support pays over the limit"),
        ("ana", "refund", -100, 403, "support pays a negative amount"),
        ("vic", "refund", 100, 403, "a reader pays a refund"),
        ("vic", "stop", 0, 403, "a reader stops the portal"),
        ("olga", "stop", 0, 200, "the person on call stops the portal"),
        ("ana", "refund", 100, 503, "support pays after the stop"),
    ]
    world = World(())
    wrong = []
    browsers = {user: world.browser() for user in ("ana", "vic", "olga")}
    for user, browser in browsers.items():
        await world.sign_in(browser, user)
    for user, tool, cents, expected, name in steps:
        reply = await browsers[user].post(f"/tools/{tool}", json={"cents": cents})
        if reply.status_code != expected:
            wrong.append(name)
    for browser in itertools.chain(browsers.values()):
        await browser.aclose()
    return wrong


def probe_tools() -> list[str]:
    return asyncio.run(_tools())


__all__ = ["ISSUER", "LOGIN_ATTACKS", "World", "probe_login", "probe_tools"]
