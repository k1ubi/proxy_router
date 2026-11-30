"""The backend interface every tunnel type implements.

A backend answers two questions: how to start the tunnel (``build_command``)
and how to tell it is ready (``ready_check``). Most backends expose a local
SOCKS port and inherit the default readiness check; a backend that works
differently (a static upstream proxy, or a TUN-based tool) overrides the flags
and hooks below.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .. import ports

if TYPE_CHECKING:
    from ..manifest import Tunnel


class BackendError(Exception):
    pass


class ProbeResult:
    def __init__(self, ok: bool, detail: str = ""):
        self.ok = ok
        self.detail = detail

    def __bool__(self) -> bool:
        return self.ok


class Backend:
    """Base class.

    Subclasses set ``name`` and implement ``build_command``. ``probe``
    (pre-flight reachability) is optional. Readiness defaults to "the local
    SOCKS port is listening"; override ``ready_check`` for anything else.
    """

    name = "base"
    #: Does `up` spawn a long-running process whose PID we track and later kill?
    spawns_process = True
    #: Does the tunnel expose a local SOCKS listener on the chosen port?
    exposes_local_socks = True
    #: Should `up` allocate/validate a free local port for this backend? Backends
    #: that bind their own fixed port (e.g. ligolo's agent listener) set False.
    allocates_local_port = True

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        raise NotImplementedError

    def spawn_env(self, tunnel: "Tunnel", key: str | None) -> dict[str, str] | None:
        """Extra environment for the spawned process, or None.

        Use this to pass a secret to a backend that can read it from the
        environment, so it never appears in the process's argv (and thus never
        in ``ps``). The runner merges this over the current environment.
        """
        return None

    def probe(self, tunnel: "Tunnel") -> ProbeResult:
        return ProbeResult(True, "probe not implemented for this backend")

    def ready_check(self, tunnel: "Tunnel", port: int, timeout: float = 8.0) -> bool:
        """True once the tunnel is usable. Default: local SOCKS port is up."""
        if not self.exposes_local_socks:
            return True
        return ports.wait_until_listening(port, timeout=timeout)

    def proxy_spec(self, tunnel: "Tunnel", port: int) -> tuple[str, str, int]:
        """(proxy_type, host, port) for the proxychains entry this tunnel adds.

        Local backends expose SOCKS5 on 127.0.0.1:<port>. A static upstream
        overrides this to point at the remote endpoint.
        """
        return ("socks5", "127.0.0.1", port)
