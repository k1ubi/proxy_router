"""proxy_router: a small pivot/tunnel manager for authorized engagements.

Backends: Neo-reGeorg, ssh -D, chisel, static upstream, ligolo-ng, frp and
WireGuard. Features: state tracking, per-session proxychains configs and
multi-hop chaining, a rotating SOCKS front-end, engagement expiry, a health
watch with webhook alerts, an audit log, group spin-up, --dry-run and JSON
output.
"""

__version__ = "1.0.0"
