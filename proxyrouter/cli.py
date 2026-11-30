"""Command-line interface.

Phase 1 adds subcommands (``list``, ``up``, ``down``, ``status``) while keeping
the original flags (``-l/--list``, ``-id/--proxy-id``, ``-p/--port``,
``-kk/--killall``, ``--proxychain``, ``--clean``) working as aliases for one
release, so existing muscle memory and scripts don't break.
"""

from __future__ import annotations

import argparse
import sys

from . import ports, proxychains
from .backends.base import BackendError
from .manifest import ManifestError, load_tunnels, select_tunnel
from .runner import LaunchError, launch
from .secrets import SecretError
from .state import Store

LEGACY_FLAGS = {
    "-l", "--list", "-id", "--proxy-id", "-p", "--port",
    "-kk", "--killall", "--proxychain", "--clean",
}


# ---------- shared actions ----------

def _fmt_uptime(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{s:02d}s"
    return f"{s}s"


def do_list() -> int:
    try:
        tunnels = load_tunnels()
    except ManifestError as exc:
        print(f"[ERROR] {exc}")
        return 1
    if not tunnels:
        print("(manifest is empty)")
        return 0
    for t in tunnels:
        extra = f" [{', '.join(t.tags)}]" if t.tags else ""
        print(f"ID: {t.id}, Type: {t.type}, Country: {t.country}{extra}")
    return 0


def do_status(store: Store) -> int:
    records = store.prune_dead()
    if not records:
        print("No active tunnels.")
        return 0
    print(f"{'ID':<10} {'BACKEND':<14} {'PORT':<6} {'PID':<8} {'UP':<8} STATE")
    for r in records:
        state = "ready" if ports.is_listening(r.port) else "starting/stale"
        print(
            f"{r.tunnel_id:<10} {r.backend:<14} {r.port:<6} {r.pid:<8} "
            f"{_fmt_uptime(r.uptime()):<8} {state}"
        )
    return 0


def do_up(tunnel_id: str, port, *, check: bool, use_proxychain: bool,
          store: Store) -> int:
    try:
        tunnel = select_tunnel(tunnel_id)
    except ManifestError as exc:
        print(f"[ERROR] {exc}")
        return 1
    if tunnel is None:
        print(f"[ERROR] Proxy ID '{tunnel_id}' is not in the manifest.")
        return 1
    try:
        result = launch(tunnel, port, check=check, store=store)
    except (LaunchError, BackendError, SecretError, ValueError) as exc:
        print(f"[ERROR] {exc}")
        return 1
    r = result.record
    print(
        f"[SUCCESS] Tunnel '{r.tunnel_id}' up on 127.0.0.1:{r.port} "
        f"(pid {r.pid}, probe: {result.probe_detail})"
    )
    print(f"          Logs: {r.log_path}")
    if use_proxychain:
        proxychains.add_tunnel(r.port)
    return 0


def do_down(selector: str, store: Store) -> int:
    store.prune_dead()
    if selector == "all":
        records = store.records()
        if not records:
            print("[INFO] No tracked tunnels to stop.")
            return 0
        for r in records:
            store.stop(r)
        print(f"[INFO] Stopped {len(records)} tunnel(s).")
        return 0
    matches = store.find(selector)
    if not matches:
        print(f"[INFO] No tracked tunnel matches '{selector}'.")
        return 1
    for r in matches:
        store.stop(r)
    print(f"[INFO] Stopped {len(matches)} tunnel(s) matching '{selector}'.")
    return 0


# ---------- legacy flag mode ----------

def _run_legacy(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="router.py",
        description="Legacy flag interface (kept for compatibility).",
    )
    parser.add_argument("-l", "--list", action="store_true", help="Show proxies.")
    parser.add_argument("-id", "--proxy-id", help="Select the proxy ID.")
    parser.add_argument("-p", "--port", help="Local port to forward (or 'auto').")
    parser.add_argument("-kk", "--killall", action="store_true",
                        help="Stop all tunnels this tool started.")
    parser.add_argument("--no-check", action="store_true",
                        help="Skip the pre-flight reachability probe.")
    parser.add_argument("--proxychain", action="store_true",
                        help="Add tunnel to /etc/proxychains4.conf.")
    parser.add_argument("--clean", action="store_true",
                        help="Remove all #router_tunnel entries from proxychains config.")
    args = parser.parse_args(argv)
    store = Store()

    if args.killall:
        return do_down("all", store)
    if args.list:
        do_list()
    rc = 0
    if args.proxy_id and args.port:
        rc = do_up(args.proxy_id, args.port, check=not args.no_check,
                   use_proxychain=args.proxychain, store=store)
    elif args.proxy_id or args.port:
        print("[ERROR] Both --proxy-id and --port are required to start a tunnel.")
        rc = 1
    if args.clean:
        proxychains.clean()
    return rc


# ---------- subcommand mode ----------

def _run_subcommands(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="router.py",
        description="proxy_router: manage pivot tunnels for authorized engagements.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="Show tunnels defined in the manifest.")

    p_up = sub.add_parser("up", help="Start a tunnel.")
    p_up.add_argument("id", help="Tunnel ID from the manifest.")
    p_up.add_argument("-p", "--port", default="auto",
                      help="Local port, or 'auto' (default).")
    p_up.add_argument("--no-check", action="store_true",
                      help="Skip the pre-flight reachability probe.")
    p_up.add_argument("--proxychain", action="store_true",
                      help="Also add the tunnel to /etc/proxychains4.conf.")

    p_down = sub.add_parser("down", help="Stop a tunnel by id, port, or 'all'.")
    p_down.add_argument("selector", help="Tunnel id, port, or 'all'.")

    sub.add_parser("status", help="Show running tunnels this tool started.")

    args = parser.parse_args(argv)
    store = Store()

    if args.command == "list":
        return do_list()
    if args.command == "status":
        return do_status(store)
    if args.command == "up":
        return do_up(args.id, args.port, check=not args.no_check,
                     use_proxychain=args.proxychain, store=store)
    if args.command == "down":
        return do_down(args.selector, store)
    return 2


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        _run_subcommands(["-h"])
        return 0
    # Route to legacy mode if any legacy flag is present, else subcommands.
    if any(a in LEGACY_FLAGS for a in argv):
        return _run_legacy(argv)
    return _run_subcommands(argv)


if __name__ == "__main__":
    raise SystemExit(main())
