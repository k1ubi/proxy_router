"""Port probing and allocation.

Phase 0 fixed the original race in a limited way: the old ``select_port`` bound
a port and released it immediately, so another process could take it before the
backend bound it. We can't hold the exact port a child must bind, so instead the
caller launches the backend straight after allocation and then waits for the
backend's listener to actually come up (``wait_until_listening``). If it never
does, the port was lost and the caller reports failure rather than claiming
success.
"""

from __future__ import annotations

import socket
import time

DEFAULT_RANGE = range(1080, 1180)


def is_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def is_listening(port: int, host: str = "127.0.0.1") -> bool:
    """True if something accepts TCP connections on the port (backend is up)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def pick_free(candidates=DEFAULT_RANGE, host: str = "127.0.0.1") -> int | None:
    for port in candidates:
        if is_free(port, host):
            return port
    return None


def wait_until_listening(
    port: int, timeout: float = 8.0, host: str = "127.0.0.1"
) -> bool:
    """Poll until the backend's listener answers on ``port`` or ``timeout``."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_listening(port, host):
            return True
        time.sleep(0.25)
    return False
