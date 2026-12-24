"""Refuse non-loopback connections so the offline claim is enforced, not assumed.

Used as a library by conftest.py, and as a launcher by validate.py:
    python tools/offline.py <module> [args...]
This guards against accidental network use. It is not a security sandbox.
"""

import ipaddress
import runpy
import socket
import sys
from typing import Any

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


def _is_local(host: object) -> bool:
    if host is None or host in ("", "localhost", b"localhost"):
        return True
    text = host.decode() if isinstance(host, bytes) else str(host)
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _check(sock: socket.socket, address: Any) -> None:  # noqa: ANN401
    if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_local(address[0]):
        raise OSError(f"network blocked in offline mode: {address[0]}")


def block_network() -> None:
    def connect(self: socket.socket, address: Any) -> None:  # noqa: ANN401
        _check(self, address)
        _real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:  # noqa: ANN401
        _check(self, address)
        return _real_connect_ex(self, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if not _is_local(host):
            raise OSError(f"network blocked in offline mode: {host}")
        return _real_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo


if __name__ == "__main__":
    module = sys.argv[1]
    sys.argv = sys.argv[1:]
    sys.path[0] = ""
    block_network()
    runpy.run_module(module, run_name="__main__", alter_sys=True)
