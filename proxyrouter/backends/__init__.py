"""Tunnel backends.

Phase 0/1 ships only Neo-reGeorg, but behind the small ``Backend`` interface so
Phase 3 (chisel, ligolo-ng, ssh -D, upstream proxy) can be added without
touching the CLI or the state store.
"""

from __future__ import annotations

from .base import Backend, BackendError
from .chisel import ChiselBackend
from .frp import FrpBackend
from .ligolo import LigoloBackend
from .neoreg import NeoReGeorgBackend
from .ssh import SSHBackend
from .upstream import UpstreamBackend
from .wireguard import WireGuardBackend

_REGISTRY: dict[str, Backend] = {}


def register(backend: Backend) -> None:
    _REGISTRY[backend.name.lower()] = backend


def get(type_name: str) -> Backend:
    backend = _REGISTRY.get(str(type_name).lower())
    if backend is None:
        known = ", ".join(sorted(_REGISTRY)) or "(none)"
        raise BackendError(f"Unknown tunnel type '{type_name}'. Known: {known}")
    return backend


register(NeoReGeorgBackend())
register(SSHBackend())
register(ChiselBackend())
register(UpstreamBackend())
register(LigoloBackend())
register(FrpBackend())
register(WireGuardBackend())


def available() -> list[str]:
    return sorted(_REGISTRY)


__all__ = ["Backend", "BackendError", "available", "get", "register"]
