"""Run a command through one or more running tunnels via proxychains.

Phase 2: this is the safe default path. It resolves the live port(s) for a
selector from the state store, writes a per-session proxychains config, and
execs ``proxychains4 -f <config> -- <command>``. Nothing in ``/etc`` is touched.
"""

from __future__ import annotations

import shutil
import subprocess

from . import proxychains
from .state import Store


class ChainError(Exception):
    pass


def _find_proxychains() -> str:
    for name in ("proxychains4", "proxychains"):
        path = shutil.which(name)
        if path:
            return path
    raise ChainError(
        "proxychains4 not found on PATH. Install proxychains-ng, or use "
        "'conf' to get the config path and run it yourself."
    )


_PROXYCHAINS_TYPES = {"socks4", "socks5", "http"}


def resolve_specs(selector: str, store: Store | None = None) -> list[tuple[str, str, int]]:
    """The single proxy spec for one selector (tunnel id or port).

    A spec is (proxy_type, host, port). One selector means one hop: if several
    live records match (e.g. leftover duplicates), the newest wins, so
    ``pc <id>`` never silently becomes a duplicated multi-hop chain.
    """
    store = store or Store()
    store.prune_dead()
    matches = store.find(selector)
    if not matches:
        raise ChainError(
            f"No running tunnel matches '{selector}'. Start one with 'up' first."
        )
    record = max(matches, key=lambda r: r.started_at)
    if record.proxy_type not in _PROXYCHAINS_TYPES:
        raise ChainError(
            f"Tunnel '{selector}' is a {record.proxy_type} tunnel, which "
            "proxychains can't use (ligolo routes via TUN and the host routing "
            "table, not a proxy)."
        )
    return [(record.proxy_type, record.host, record.port)]


def resolve_chain(selector: str, store: Store | None = None) -> list[tuple[str, str, int]]:
    """Resolve a chain from a comma-separated selector, in hop order.

    ``pc a,b -- nmap t`` routes operator traffic a -> b -> target: proxychains
    chains the entries in the order given (strict_chain).
    """
    store = store or Store()
    store.prune_dead()
    specs: list[tuple[str, str, int]] = []
    for part in (p.strip() for p in selector.split(",")):
        if part:
            specs.extend(resolve_specs(part, store))
    if not specs:
        raise ChainError(f"No running tunnel matches '{selector}'.")
    return specs


def _conf_name(selector: str) -> str:
    return selector.replace(",", "-").replace(" ", "")


def write_conf(selector: str, store: Store | None = None):
    specs = resolve_chain(selector, store)
    return proxychains.write_session_conf(specs, _conf_name(selector)), specs


def run_through(selector: str, command: list[str],
                store: Store | None = None) -> int:
    """Exec ``command`` through the tunnel(s) matching ``selector``."""
    if not command:
        raise ChainError("No command given. Usage: pc <id> -- <command ...>")
    conf_path, specs = write_conf(selector, store)
    binary = _find_proxychains()
    full = [binary, "-f", str(conf_path), *command]
    routed = ", ".join(f"{t}://{h}:{p}" for t, h, p in specs)
    print(f"[INFO] Routing through {routed} via {conf_path}")
    try:
        return subprocess.call(full)
    except OSError as exc:
        raise ChainError(f"Failed to run proxychains: {exc}") from exc
