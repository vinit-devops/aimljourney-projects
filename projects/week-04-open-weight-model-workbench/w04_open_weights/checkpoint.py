"""Save weights in a format that cannot run code, and prove they are the ones you approved.

The file layout follows safetensors: an 8-byte length, a JSON header, then raw numbers. This is a
subset for teaching. Use the real library for real models.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

DTYPES = {"F32": np.dtype("<f4"), "U8": np.dtype("u1")}
MAX_HEADER = 1_000_000
MANIFEST = "manifest.json"
MAY_RUN_CODE = {".pkl", ".pickle", ".pt", ".pth", ".bin", ".ckpt", ".joblib", ".py"}


class CheckpointError(Exception):
    pass


def save_tensors(path: Path, tensors: Mapping[str, NDArray[np.generic]]) -> int:
    header: dict[str, object] = {}
    body = b""
    for name, array in sorted(tensors.items()):
        kind = "U8" if array.dtype == np.uint8 else "F32"
        raw = array.astype(DTYPES[kind]).tobytes()
        offsets = [len(body), len(body) + len(raw)]
        header[name] = {"dtype": kind, "shape": list(array.shape), "data_offsets": offsets}
        body += raw
    head = json.dumps(header).encode()
    path.write_bytes(len(head).to_bytes(8, "little") + head + body)
    return path.stat().st_size


def load_tensors(path: Path) -> dict[str, NDArray[np.generic]]:
    """Check every length before using it. A header is input from a stranger."""
    data = path.read_bytes()
    size = int.from_bytes(data[:8], "little")
    if len(data) < 8 or size > min(MAX_HEADER, len(data) - 8):
        raise CheckpointError(f"{path.name}: header length is impossible")
    body = data[8 + size :]
    out: dict[str, NDArray[np.generic]] = {}
    try:
        for name, info in json.loads(data[8 : 8 + size]).items():
            dtype, (start, end) = DTYPES[info["dtype"]], info["data_offsets"]
            expected = int(np.prod(info["shape"], dtype=np.int64)) * dtype.itemsize
            if not 0 <= start <= end <= len(body) or end - start != expected:
                raise CheckpointError(f"{path.name}: {name} points outside the file")
            out[name] = np.frombuffer(body[start:end], dtype).reshape(info["shape"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise CheckpointError(f"{path.name}: unreadable header") from exc
    return out


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Source:
    """Where a checkpoint came from. Write it down while you still know."""

    name: str
    license: str
    parent: str  # Manifest digest of the model this was derived from, or "none".
    method: str


def write_manifest(folder: Path, source: Source) -> str:
    """Record every file and return the manifest's own digest, to be stored somewhere else."""
    files = {
        p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
        for p in sorted(folder.iterdir())
        if p.name != MANIFEST
    }
    path = folder / MANIFEST
    path.write_text(json.dumps({**vars(source), "files": files}, indent=2, sort_keys=True))
    return digest(path)


def verify(folder: Path, approved_digest: str) -> dict[str, object]:
    """Refuse the folder unless it is exactly what was approved. Nothing is loaded before this."""
    path = folder / MANIFEST
    if not path.is_file():
        raise CheckpointError("no manifest, so there is nothing to check against")
    if digest(path) != approved_digest:
        raise CheckpointError("manifest is not the one that was approved")
    manifest = json.loads(path.read_text())
    present = {p.name for p in folder.iterdir()} - {MANIFEST}
    if unsafe := sorted(n for n in present if Path(n).suffix.lower() in MAY_RUN_CODE):
        raise CheckpointError(f"{unsafe[0]}: this format can run code when it is loaded")
    if present != set(manifest["files"]):
        odd = sorted(present ^ set(manifest["files"]))
        raise CheckpointError(f"files differ from the manifest: {', '.join(odd)}")
    for name, info in manifest["files"].items():
        if digest(folder / name) != info["sha256"]:
            raise CheckpointError(f"{name}: contents changed since approval")
    return manifest
