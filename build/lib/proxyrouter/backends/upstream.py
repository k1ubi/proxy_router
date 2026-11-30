"""Static upstream proxy backend.

Not a tunnel this tool launches — an existing SOCKS/HTTP proxy you want to route
through (a corporate proxy, a teammate's tunnel, a cloud egress). ``up`` records
the endpoint so it joins ``conf``/``pc`` and, later, multi-hop chains. Nothing is
spawned and ``down`` just forgets it. Manifest ``options``:

    host          (required) proxy host
    port          (required) proxy port
    proxy_type    socks5 | socks4 | http  (default: socks5)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel

_VALID_TYPES = {"socks5", "socks4", "http"}


class UpstreamBackend(Backend):
    name = "upstream"
    spawns_process = False
    exposes_local_socks = False

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        raise BackendError("upstream is a static proxy; it is not launched.")

    def proxy_spec(self, tunnel: "Tunnel", port: int) -> tuple[str, str, int]:
        opts = tunnel.options
        host = opts.get("host")
        remote_port = opts.get("port")
        if not host or not remote_port:
            raise BackendError(
                f"upstream tunnel '{tunnel.id}' needs options.host and options.port"
            )
        proxy_type = str(opts.get("proxy_type", "socks5")).lower()
        if proxy_type not in _VALID_TYPES:
            raise BackendError(
                f"upstream tunnel '{tunnel.id}' proxy_type must be one of "
                f"{', '.join(sorted(_VALID_TYPES))}"
            )
        return (proxy_type, str(host), int(remote_port))
