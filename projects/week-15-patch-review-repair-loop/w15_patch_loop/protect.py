"""The protected branch. Git runs this file as the server's `update` hook on every push.

It uses only the standard library, and it trusts nothing the pusher says: it reads the commits
and the signed approval records itself.
"""

import hashlib
import hmac
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

ZERO = "0" * 40
KEY_FILE = "approver.key"


class Refused(Exception):
    """The push breaks a rule of the protected branch."""


def hook_script() -> str:
    command = f"{shlex.quote(sys.executable)} -I -B {shlex.quote(str(Path(__file__).resolve()))}"
    return f'#!/bin/sh\nexec {command} "$@"\n'


def _signature(key: bytes, record: dict[str, str]) -> str:
    body = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def write_approval(origin: Path, record: dict[str, str]) -> Path:
    """Sign a provenance record. In production only the approval service would hold the key."""
    signed = {**record, "signature": _signature((origin / KEY_FILE).read_bytes(), record)}
    path = origin / "approvals" / f"{record['commit']}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n")
    return path


def read_approval(origin: Path, commit: str) -> dict[str, str]:
    """Return a record that is genuine and belongs to this commit, or refuse."""
    path = origin / "approvals" / f"{commit}.json"
    if not path.exists():
        raise Refused(f"commit {commit[:7]} has no approval record")
    record: dict[str, str] = json.loads(path.read_text())
    signature = record.pop("signature", "")
    expected = _signature((origin / KEY_FILE).read_bytes(), record)
    if not hmac.compare_digest(signature, expected):
        raise Refused(f"approval for {commit[:7]} has a bad signature")
    if record["commit"] != commit:
        raise Refused(f"approval names commit {record['commit'][:7]}, not {commit[:7]}")
    return record


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    # Git sets the variables that find the incoming objects, so the hook keeps its environment.
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        text=True,
        capture_output=True,
        timeout=30,
    )


def check_push(origin: Path, ref: str, old: str, new: str) -> None:
    if ref != "refs/heads/main":
        return
    if new == ZERO:
        raise Refused("main can't be deleted")
    if _git("merge-base", "--is-ancestor", old, new).returncode:
        raise Refused("only fast-forward pushes are allowed, history can't be rewritten")
    for commit in _git("rev-list", f"{old}..{new}").stdout.split():
        record = read_approval(origin, commit)
        tree, author = _git("log", "-1", "--format=%T %an", commit).stdout.split()
        if record["tree"] != tree:
            raise Refused(f"approval for {commit[:7]} covers different content")
        if record["approver"] == author:
            raise Refused(f"{author} can't approve their own commit")


def main() -> int:
    ref, old, new = sys.argv[1:4]
    try:
        check_push(Path(os.environ.get("GIT_DIR", ".")).resolve(), ref, old, new)
    except Refused as exc:
        print(f"protected branch: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
