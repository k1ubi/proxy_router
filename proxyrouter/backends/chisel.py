"""chisel client backend.

Runs ``chisel client <server> 127.0.0.1:<port>:socks`` to expose a local SOCKS5
proxy over an HTTP-tunnelled chisel link. Manifest ``options``:

    server        (required) chisel server URL, e.g. https://host:8080
    fingerprint   server key fingerprint to pin
    extra         list of extra chisel arguments

``psw`` (or options.auth) is passed as ``--auth user:pass`` and masked in output.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel


class ChiselBackend(Backend):
    name = "chisel"

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        opts = tunnel.options
        server = opts.get("server") or tunnel.url
        if not server:
            raise BackendError(f"chisel tunnel '{tunnel.id}' needs options.server")

        cmd = ["chisel", "client"]
        auth = key or opts.get("auth")
        if auth:
            cmd += ["--auth", auth]
        if opts.get("fingerprint"):
            cmd += ["--fingerprint", str(opts["fingerprint"])]
        extra = opts.get("extra", [])
        if isinstance(extra, list):
            cmd += [str(x) for x in extra]
        cmd += [str(server), f"127.0.0.1:{port}:socks"]
        return cmd
