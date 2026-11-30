"""WireGuard backend (wg-quick).

WireGuard is a VPN: it routes through a TUN interface and the host routing
table (via the peer's ``AllowedIPs``), not a local SOCKS port. So, like the
ligolo backend, this is modelled as a ``tun`` endpoint that ``pc``/``conf``/
``rotate`` correctly skip — it could never work in a proxychains config.

Unlike the SOCKS backends there is no long-running process to supervise:
``wg-quick up`` configures the interface and returns, and ``wg-quick down``
tears it back down. This backend therefore uses the runner's one-shot
activator path — ``up`` runs the setup command and records the teardown
command, so ``down`` (and ``teardown``) deactivate the interface cleanly.

``wg-quick`` almost always needs root (it creates the TUN device and edits the
routing table); run proxy-router with the privileges that allows, or activate
the interface yourself and use this only for bookkeeping.

Manifest ``options``:
    config          (required) wg-quick config: a path to a .conf, or the name
                    of an interface configured under /etc/wireguard
    wg_quick_bin    wg-quick binary (default: wg-quick)
    interface       interface name for route hints (default: derived from
                    the config's basename)
    endpoint        peer endpoint host, recorded for reference (cosmetic)
    routes          subnets to print `ip route add` hints for (usually handled
                    by the peer's AllowedIPs; hints are for extra routes)
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel


class WireGuardBackend(Backend):
    name = "wireguard"
    spawns_process = False        # wg-quick configures and exits
    exposes_local_socks = False   # routes via TUN, not a SOCKS port
    allocates_local_port = False

    def _config(self, tunnel: "Tunnel") -> str:
        config = tunnel.options.get("config")
        if not config:
            raise BackendError(
                f"wireguard tunnel '{tunnel.id}' needs options.config "
                "(a path to a wg-quick .conf, or an interface name)"
            )
        return str(config)

    def _interface(self, tunnel: "Tunnel") -> str:
        iface = tunnel.options.get("interface")
        if iface:
            return str(iface)
        # wg-quick derives the interface from the config file's stem.
        return Path(self._config(tunnel)).stem

    def setup_command(self, tunnel: "Tunnel", key: str | None) -> list[str]:
        binary = tunnel.options.get("wg_quick_bin", "wg-quick")
        return [binary, "up", self._config(tunnel)]

    def teardown_command(self, tunnel: "Tunnel") -> list[str]:
        binary = tunnel.options.get("wg_quick_bin", "wg-quick")
        return [binary, "down", self._config(tunnel)]

    def proxy_spec(self, tunnel: "Tunnel", port: int) -> tuple[str, str, int]:
        # "tun" marks a non-proxychains tunnel; host is the peer endpoint if
        # known, else the interface name. Port is not meaningful here.
        host = tunnel.options.get("endpoint") or self._interface(tunnel)
        return ("tun", str(host), 0)

    def route_hints(self, tunnel: "Tunnel") -> list[str]:
        iface = self._interface(tunnel)
        routes = tunnel.options.get("routes", [])
        return [f"sudo ip route add {subnet} dev {iface}" for subnet in routes]
