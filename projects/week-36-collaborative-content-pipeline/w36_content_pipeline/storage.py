"""Where file contents live. The pipeline knows four functions and not which class provides them."""

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Protocol


def key_for(data: bytes) -> str:
    """Content decides the name, so the same file is stored once and can't change unnoticed."""
    return hashlib.sha256(data).hexdigest()


class Blobs(Protocol):
    def put(self, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def keys(self) -> set[str]: ...


class MemoryBlobs:
    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    def put(self, data: bytes) -> str:
        key = key_for(data)
        self._data[key] = data
        return key

    def get(self, key: str) -> bytes:
        return self._data[key]

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def keys(self) -> set[str]:
        return set(self._data)


class FolderBlobs:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if len(key) != 64 or set(key) - set("0123456789abcdef"):
            raise KeyError(key)  # Also stops "../" from leaving the folder.
        return self.folder / key

    def put(self, data: bytes) -> str:
        key = key_for(data)
        handle, name = tempfile.mkstemp(dir=self.folder, suffix=".part")
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, self._path(key))  # Readers see the whole file or no file.
        return key

    def get(self, key: str) -> bytes:
        try:
            data = self._path(key).read_bytes()
        except FileNotFoundError:
            raise KeyError(key) from None
        if key_for(data) != key:
            raise ValueError(f"stored file {key[:12]} is damaged")
        return data

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def keys(self) -> set[str]:
        return {p.name for p in self.folder.iterdir() if p.suffix != ".part"}
