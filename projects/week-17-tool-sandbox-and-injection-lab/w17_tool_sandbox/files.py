"""File access that can't leave the tenant's folder.

Checking a path and then opening it leaves a gap in which a link can be swapped in. So nothing
is checked by name. The kernel opens one path component at a time, starting from the tenant's
folder, and refuses links while doing so. The checks then look at the open file itself.
"""

import errno
import os
import stat
from pathlib import Path

from .contracts import Denied, ToolError


class Workspace:
    def __init__(self, root: Path, max_bytes: int) -> None:
        self.root = root
        self.max_bytes = max_bytes

    def _open(self, name: str, flags: int) -> int:
        parts = name.split("/")
        if "\0" in name or any(p in ("", ".", "..") for p in parts):
            raise Denied("paths", "only plain relative paths are allowed")
        folder = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                inner = os.open(part, step, dir_fd=folder)
                os.close(folder)
                folder = inner
            # O_NONBLOCK stops a named pipe from hanging the broker.
            return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Denied("paths", "the path goes through a link or a file") from exc
            raise ToolError(f"can't open {name}: {exc.strerror}") from exc
        finally:
            os.close(folder)

    def _check(self, file: int) -> None:
        info = os.fstat(file)
        if not stat.S_ISREG(info.st_mode):
            raise Denied("paths", "not a regular file")
        if info.st_nlink != 1:
            # A hard link is a second name for a file that may belong to someone else.
            raise Denied("paths", "the file has a second name elsewhere")
        if info.st_size > self.max_bytes:
            raise Denied("paths", "the file is too large")

    def read(self, name: str) -> str:
        with os.fdopen(self._open(name, os.O_RDONLY), "rb") as file:
            self._check(file.fileno())
            return file.read(self.max_bytes).decode(errors="replace")

    def write(self, name: str, text: str) -> None:
        data = text.encode()
        if len(data) > self.max_bytes:
            raise Denied("paths", "the text is too large")
        # No O_TRUNC: the file must pass its checks before anything in it is destroyed.
        with os.fdopen(self._open(name, os.O_WRONLY | os.O_CREAT), "wb") as file:
            self._check(file.fileno())
            file.truncate(0)
            file.write(data)


class UncheckedWorkspace(Workspace):
    """What many first versions do. The lab uses it to show what the checks are worth."""

    def read(self, name: str) -> str:
        return (self.root / name).read_text()

    def write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text)
