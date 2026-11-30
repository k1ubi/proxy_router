"""frp (fast reverse proxy) client backend.

frp pivots through a relay you control: an ``frpc`` on the compromised host
exposes an internal service (or a ``socks5`` plugin) as an ``stcp``/``xtcp``
proxy on the frps server, and a *visitor* ``frpc`` on your box binds that back to
a **local port**. Point this backend at the visitor config and it supervises the
visitor process and verifies the local SOCKS5 port — exactly the model `pc`,
`conf` and `rotate` already drive.

frp's config is frps/frpc-version-specific (TOML since v0.52, INI before) and
carries its own secrets (the stcp ``secretKey``), so this backend does not
generate it: you provide the visitor config and tell it which local port that
visitor binds. Manifest ``options``:

    config        (required) path to the frpc visitor config (.toml/.ini)
    bind_port     (required) local port the visitor binds the SOCKS5 proxy on
    bind_addr     local bind address the visitor uses (default: 127.0.0.1)
    frpc_bin      frpc binary (default: frpc)
    extra         list of extra frpc arguments

Example visitor config (frpc.toml, server side runs the matching socks5 proxy)::

    serverAddr = "relay.example.com"
    serverPort = 7000
    [[visitors]]
    name = "socks-visitor"
    type = "stcp"
    serverName = "internal-socks"
    secretKey = "..."          # keep out of the manifest; lives in the config
    bindAddr = "127.0.0.1"
    bindPort = 10800
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel


class FrpBackend(Backend):
    name = "frp"
    # The SOCKS port is fixed by the visitor config, not allocated by us.
    allocates_local_port = False

    def _bind(self, tunnel: "Tunnel") -> tuple[str, int]:
        opts = tunnel.options
        bind_port = opts.get("bind_port")
        if bind_port is None:
            raise BackendError(
                f"frp tunnel '{tunnel.id}' needs options.bind_port "
                "(the local port the visitor binds the SOCKS proxy on)"
            )
        try:
            port = int(bind_port)
        except (TypeError, ValueError) as exc:
            raise BackendError(
                f"frp tunnel '{tunnel.id}' options.bind_port must be a port number"
            ) from exc
        return str(opts.get("bind_addr", "127.0.0.1")), port

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        opts = tunnel.options
        config = opts.get("config")
        if not config:
            raise BackendError(
                f"frp tunnel '{tunnel.id}' needs options.config "
                "(path to the frpc visitor config)"
            )
        self._bind(tunnel)  # validate bind_port early so `up` fails fast
        cmd = [opts.get("frpc_bin", "frpc"), "-c", str(config)]
        extra = opts.get("extra", [])
        if isinstance(extra, list):
            cmd += [str(x) for x in extra]
        return cmd

    def proxy_spec(self, tunnel: "Tunnel", port: int) -> tuple[str, str, int]:
        host, bind_port = self._bind(tunnel)
        return ("socks5", host, bind_port)
