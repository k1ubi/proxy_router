"""ligolo-ng backend.

ligolo-ng is different from the SOCKS backends: the operator runs a *proxy* that
listens for *agents* calling back from compromised hosts, and traffic is routed
through a TUN interface and the host routing table, not a local SOCKS port. So
this backend manages the proxy process lifecycle (start, supervise, stop, log,
readiness on the agent listener) and records the tunnel as a TUN endpoint, which
`pc`/`conf`/`rotate` correctly skip (they only drive SOCKS).

What this backend does NOT do: it does not drive ligolo's interactive session
menu to start a per-agent tunnel or add routes — that step needs an attached
session (and usually root for the TUN device), so it stays manual. Use
``options.routes`` to have `up` print the `ip route add` lines you'll want once
an agent is connected.

Manifest ``options``:
    proxy_bin       ligolo proxy binary (default: ligolo-proxy)
    listen          agent listener address (default: 0.0.0.0:11601)
    selfcert        use a self-signed cert (default: true)
    agent_password  shared agent password (or set via psw / env:NAME)
    tun             TUN interface name to suggest in route hints (default: ligolo)
    routes          list of subnets to print `ip route add` hints for
    extra           list of extra proxy arguments
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .. import ports
from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel

_DEFAULT_LISTEN = "0.0.0.0:11601"


def _listen_port(listen: str) -> int:
    try:
        return int(listen.rsplit(":", 1)[1])
    except (IndexError, ValueError) as exc:
        raise BackendError(f"Invalid ligolo listen address '{listen}'") from exc


class LigoloBackend(Backend):
    name = "ligolo-ng"
    exposes_local_socks = False      # routes via TUN, not a SOCKS port
    allocates_local_port = False     # binds its own agent listener port

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        opts = tunnel.options
        binary = opts.get("proxy_bin", "ligolo-proxy")
        listen = opts.get("listen", _DEFAULT_LISTEN)
        cmd = [binary, "-laddr", listen]
        if opts.get("selfcert", True):
            cmd.append("-selfcert")
        password = key or opts.get("agent_password")
        if password:
            cmd += ["-agentpassword", password]
        extra = opts.get("extra", [])
        if isinstance(extra, list):
            cmd += [str(x) for x in extra]
        return cmd

    def proxy_spec(self, tunnel: "Tunnel", port: int) -> tuple[str, str, int]:
        listen = tunnel.options.get("listen", _DEFAULT_LISTEN)
        # "tun" marks a non-proxychains tunnel; host is the agent listener host.
        host = listen.rsplit(":", 1)[0] or "0.0.0.0"
        return ("tun", host, _listen_port(listen))

    def ready_check(self, tunnel: "Tunnel", port: int, timeout: float = 8.0) -> bool:
        # Ready once the agent listener accepts connections.
        return ports.wait_until_listening(port, timeout=timeout, host="127.0.0.1")

    def route_hints(self, tunnel: "Tunnel") -> list[str]:
        iface = tunnel.options.get("tun", "ligolo")
        routes = tunnel.options.get("routes", [])
        return [f"sudo ip route add {subnet} dev {iface}" for subnet in routes]
