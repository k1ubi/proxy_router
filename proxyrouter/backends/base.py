"""The backend interface every tunnel type implements."""

from __future__ import annotations

from typing import TYPE_CHECKING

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
    """Base class. Subclasses set ``name`` and implement ``build_command``.

    ``probe`` (pre-flight reachability) is optional; the default skips it.
    Readiness after launch is checked by the CLI via the SOCKS port, so a
    backend only needs to say how to start itself.
    """

    name = "base"

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        raise NotImplementedError

    def probe(self, tunnel: "Tunnel") -> ProbeResult:
        return ProbeResult(True, "probe not implemented for this backend")
