"""Reproducible archives and signed provenance.

The statement follows the shape of in-toto and SLSA, and the signature covers the DSSE
encoding. One thing is simplified: HMAC uses the same key to sign and to verify, so anyone who
can check a statement could also forge one. Real systems sign with a private key.
"""

import base64
import hashlib
import hmac
import io
import json
import tarfile
from pathlib import Path

from .ledger import canonical, digest

PAYLOAD_TYPE = "application/vnd.in-toto+json"
BUILDER = "https://ci.example.com/release-builder"


class NotTrusted(Exception):
    """An artifact or its provenance doesn't meet the expectations."""


def build_archive(folder: Path) -> bytes:
    """Pack a folder so that only names and contents decide the result.

    It stays uncompressed: gzip output can differ between compression libraries.
    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            data = path.read_bytes()
            info = tarfile.TarInfo(path.relative_to(folder).as_posix())
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def naive_archive(folder: Path) -> bytes:
    """The obvious version. It also records modification times and your user name."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        tar.add(folder, arcname=".")
    return buffer.getvalue()


def explain_difference(first: bytes, second: bytes) -> list[str]:
    """Compare two archives member by member and name the fields that differ."""

    def members(data: bytes) -> dict[str, tarfile.TarInfo]:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            return {m.name: m for m in tar.getmembers()}

    a, b = members(first), members(second)
    fields = ["mtime", "mode", "uid", "uname", "size"]
    changed = {
        f for n in a.keys() & b.keys() for f in fields if getattr(a[n], f) != getattr(b[n], f)
    }
    if a.keys() != b.keys():
        changed.add("file list")
    elif list(a) != list(b):
        changed.add("order")
    return sorted(changed)


def make_statement(name: str, artifact: str, materials: dict[str, str]) -> dict[str, object]:
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": name, "digest": {"sha256": artifact}}],
        "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {
            "buildDefinition": {
                "buildType": "https://example.com/build-types/ticket-router/v1",
                "externalParameters": {"name": name},
                "resolvedDependencies": [
                    {"name": ref, "digest": {"sha256": content}}
                    for ref, content in sorted(materials.items())
                ],
            },
            "runDetails": {"builder": {"id": BUILDER}},
        },
    }


def _signature(key: bytes, payload: bytes) -> str:
    # DSSE signs the type together with the content, so one can't be passed off as another.
    kind = PAYLOAD_TYPE.encode()
    message = b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)
    return base64.b64encode(hmac.new(key, message, hashlib.sha256).digest()).decode()


def sign(statement: dict[str, object], key: bytes) -> dict[str, object]:
    payload = canonical(statement)
    return {
        "payloadType": PAYLOAD_TYPE,
        "payload": base64.b64encode(payload).decode(),
        "signatures": [{"keyid": "teaching-hmac", "sig": _signature(key, payload)}],
    }


def verify(
    envelope: dict[str, object], key: bytes, artifact: bytes, materials: dict[str, str]
) -> None:
    """Check signature, artifact, builder and ingredients, in that order.

    A valid signature alone says "someone with the key wrote this". The other checks compare
    the statement with what we decided to expect before we looked.
    """
    payload = base64.b64decode(str(envelope["payload"]))
    signatures = envelope["signatures"]
    given = signatures[0]["sig"] if isinstance(signatures, list) and signatures else ""
    if not hmac.compare_digest(str(given), _signature(key, payload)):
        raise NotTrusted("the signature doesn't match the statement")
    statement = json.loads(payload)
    if statement["subject"][0]["digest"]["sha256"] != digest(artifact):
        raise NotTrusted("the statement is about a different file")
    predicate = statement["predicate"]
    if predicate["runDetails"]["builder"]["id"] != BUILDER:
        raise NotTrusted("built by an unknown builder")
    used = predicate["buildDefinition"]["resolvedDependencies"]
    if {d["name"]: d["digest"]["sha256"] for d in used} != materials:
        raise NotTrusted("made from other ingredients than expected")
