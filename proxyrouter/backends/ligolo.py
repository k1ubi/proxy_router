"""ligolo-ng backend (not yet supported).

ligolo-ng routes through a TUN interface rather than a local SOCKS port, and its
proxy side is an interactive TUI that expects a terminal. That doesn't fit this
tool's model (spawn, wait for a SOCKS port, route via proxychains), so it needs a
separate design (TUN setup, elevated privileges, a non-interactive control path)
before it can be a managed backend. Until then this backend fails with a clear
message instead of pretending to work.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel


class LigoloBackend(Backend):
    name = "ligolo-ng"

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        raise BackendError(
            "ligolo-ng is not yet a managed backend: it uses a TUN interface and "
            "an interactive proxy, which don't fit the SOCKS/proxychains model. "
            "Run ligolo-ng manually for now; backend support is planned separately."
        )
