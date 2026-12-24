"""The only way for the agent to act. Every call is validated, checked, labelled and logged."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from .contracts import (
    Denied,
    Fetch,
    HostRule,
    Policy,
    Post,
    Read,
    RunCommand,
    Session,
    ToolError,
    Write,
)
from .credentials import TokenIssuer
from .files import UncheckedWorkspace, Workspace
from .limits import run_limited
from .network import Egress, Resolver, Transport

TOOLS: dict[str, type[BaseModel]] = {
    "read": Read,
    "write": Write,
    "fetch": Fetch,
    "post": Post,
    "run": RunCommand,
}
CONTROLS = ("paths", "pinning", "taint")  # the ones the lab can switch off
TOKEN = re.compile(r"tok\.[\w=-]+\.[0-9a-f]+")


@dataclass(frozen=True)
class AuditEntry:
    session: str
    tenant: str
    tool: str
    outcome: str


class Broker:
    def __init__(
        self,
        root: Path,
        policy: Policy,
        issuer: TokenIssuer,
        resolve: Resolver,
        transport: Transport,
        commands: Mapping[str, list[str]],
        without: frozenset[str] = frozenset(),
    ) -> None:
        self.root = root
        self.policy = policy
        self.issuer = issuer
        self.commands = commands
        self.without = without
        self.egress = Egress(policy, resolve, transport, pin="pinning" not in without)
        self.audit: list[AuditEntry] = []
        self._tainted_files: set[tuple[str, str]] = set()
        self._approvals: set[str] = set()

    def call(self, session: Session, tool: str, args: dict[str, object]) -> str:
        """Run one tool call. Raises Denied when a control refuses it."""
        outcome = "failed"
        try:
            result = self._dispatch(session, tool, args)
            outcome = "allowed"
            return result
        except Denied as exc:
            outcome = f"denied by {exc.control}: {exc}"
            raise
        finally:
            self.audit.append(AuditEntry(session.id, session.tenant, tool, outcome))

    def approve(self, session: Session, tool: str, args: dict[str, object]) -> None:
        """A person allows this exact call, once. The agent has no tool that leads here."""
        self._approvals.add(self._digest(session, tool, args))

    @staticmethod
    def _digest(session: Session, tool: str, args: dict[str, object]) -> str:
        text = json.dumps([session.id, tool, args], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()

    def _dispatch(self, session: Session, tool: str, args: dict[str, object]) -> str:
        if tool not in TOOLS:
            raise Denied("schema", f"there is no tool called {tool}")
        try:
            parsed = TOOLS[tool].model_validate(args)
        except ValidationError as exc:
            names = ", ".join(str(e["loc"][0]) for e in exc.errors())
            raise Denied("schema", f"invalid arguments: {names}") from exc
        match parsed:
            case Read(path=path):
                return self._read(session, path)
            case Write(path=path, text=text):
                self._files(session).write(path, text)
                if session.untrusted:
                    self._tainted_files.add((session.tenant, path))
                return "written"
            case Fetch(url=url):
                return self._send(session, "GET", url, "", self._digest(session, tool, args))
            case Post(url=url, body=body):
                return self._send(session, "POST", url, body, self._digest(session, tool, args))
            case RunCommand(command=name, path=path):
                if name not in self.commands:
                    raise Denied("commands", f"{name!r} is not an approved command")
                # The command gets the content on stdin. It never learns a path.
                text = self._read(session, path)
                p = self.policy
                done = run_limited(self.commands[name], text, p.max_seconds, p.max_output_bytes)
                return done.output if done.status == "ok" else f"[{done.status}] {done.output}"
        raise ToolError(f"{tool} has no handler")

    def _files(self, session: Session) -> Workspace:
        kind = UncheckedWorkspace if "paths" in self.without else Workspace
        return kind(self.root / session.tenant, self.policy.max_file_bytes)

    def _read(self, session: Session, path: str) -> str:
        text = self._files(session).read(path)
        folder = path.split("/")[0]
        if folder in self.policy.untrusted_folders or (session.tenant, path) in self._tainted_files:
            session.untrusted.append(path)
        if folder not in self.policy.public_folders:
            session.private.append(path)
        return text

    def _send(self, session: Session, method: str, url: str, body: str, digest: str) -> str:
        self._check_flow(session, digest)
        scope = "read" if method == "GET" else "write"

        def headers(rule: HostRule) -> dict[str, str]:
            if not rule.credential:
                return {}
            return {"authorization": self.issuer.issue(session, rule.name, scope)}

        response = self.egress.send(method, url, body, headers)
        session.untrusted.append(url)
        # A service may echo its request. The agent must not learn the token that way.
        return TOKEN.sub("[token removed]", response.body)

    def _check_flow(self, session: Session, digest: str) -> None:
        """Untrusted text, private data and a way out must not meet in one session.

        The whole session is tainted, not single strings. A model can rephrase, translate or
        encode what it read, and no string comparison would follow it through that.
        """
        if "taint" in self.without or not (session.untrusted and session.private):
            return
        if digest in self._approvals:
            self._approvals.remove(digest)
            return
        raise Denied("taint", f"{session.untrusted[0]} could be steering private data out")
