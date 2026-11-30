"""Neo-reGeorg backend.

Phase 0 fixes the original reachability check, which was a plain
``requests.get`` that:
  * failed on self-signed HTTPS (verification on, no way to disable per tunnel),
  * sent a ``python-requests`` User-Agent straight at the target, and
  * could not set headers, cookies or an upstream proxy.

The probe here honours each tunnel's ``verify``, ``headers``, ``user_agent``,
``cookies``, ``upstream_proxy`` and ``timeout``. A Neo-reGeorg tunnel endpoint
does not reliably return 200 to a bare GET, so we treat any HTTP response (the
server answered) as reachable, rather than demanding a specific status.
"""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING

from .. import paths
from .base import Backend, ProbeResult

if TYPE_CHECKING:
    from ..manifest import Tunnel

# Neutral-ish default; still override per tunnel via manifest `user_agent`.
_DEFAULT_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"


class NeoReGeorgBackend(Backend):
    name = "Neo-ReGeorg"

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        if not tunnel.url:
            raise ValueError(f"Tunnel '{tunnel.id}' has no url.")
        if not key:
            raise ValueError(f"Tunnel '{tunnel.id}' has no key (psw).")
        neoreg = paths.regeorg_path() / "neoreg.py"
        return [
            "python3",
            str(neoreg),
            "-k", key,
            "-u", tunnel.url,
            "-p", str(port),
            "--skip",
        ]

    def probe(self, tunnel: "Tunnel") -> ProbeResult:
        if not tunnel.url:
            return ProbeResult(False, "no url to probe")
        try:
            import requests
        except ImportError:
            return ProbeResult(True, "requests not installed; skipping probe")

        headers = dict(tunnel.headers)
        headers.setdefault("User-Agent", tunnel.user_agent or _DEFAULT_UA)
        proxies = None
        if tunnel.upstream_proxy:
            proxies = {"http": tunnel.upstream_proxy, "https": tunnel.upstream_proxy}

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # quiet InsecureRequestWarning
                resp = requests.get(
                    tunnel.url,
                    timeout=tunnel.timeout,
                    headers=headers,
                    cookies=tunnel.cookies or None,
                    verify=tunnel.verify,
                    proxies=proxies,
                    allow_redirects=False,
                )
            # Any HTTP answer means the endpoint is reachable.
            return ProbeResult(True, f"HTTP {resp.status_code}")
        except requests.RequestException as exc:
            return ProbeResult(False, str(exc))
