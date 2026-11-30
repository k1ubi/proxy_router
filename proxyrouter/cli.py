"""Command-line interface.

Subcommands: list | up <id> | down <id|port|all> | status | pc <id> -- <cmd> |
conf <id>.  The original flags (``-l/--list``, ``-id/--proxy-id``, ``-p/--port``,
``-kk/--killall``, ``--proxychain``, ``--clean``) still work as aliases for one
release.

Phase 2 proxychains change: ``--proxychain`` now writes a safe per-session
config under the runtime directory instead of editing ``/etc/proxychains4.conf``.
The old in-place system edit is still available, hardened, behind
``--system-conf`` (and ``--clean`` cleans the system config).
"""

from __future__ import annotations

import argparse
import json
import sys

from . import audit, chainrun, health, ops, ports, proxychains, rotation, runner
from .backends.base import BackendError
from .chainrun import ChainError
from .manifest import ManifestError, load_tunnels
from .runner import LaunchError, launch
from .secrets import SecretError
from .state import Store

SUBCOMMANDS = {"list", "up", "down", "status", "conf", "pc", "watch",
               "report", "teardown", "doctor", "rotate"}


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


def do_list(as_json: bool = False) -> int:
    try:
        tunnels = load_tunnels()
    except ManifestError as exc:
        print(f"[ERROR] {exc}")
        return 1
    if as_json:
        print(json.dumps([
            {"id": t.id, "type": t.type, "country": t.country, "tags": t.tags}
            for t in tunnels
        ], indent=2))
        return 0
    if not tunnels:
        print("(manifest is empty)")
        return 0
    for t in tunnels:
        extra = f" [{', '.join(t.tags)}]" if t.tags else ""
        print(f"ID: {t.id}, Type: {t.type}, Country: {t.country}{extra}")
    return 0


def _record_state(r) -> str:
    if r.pid == 0:
        return "static"
    return "ready" if ports.is_listening(r.port) else "starting/stale"


def do_status(store: Store, as_json: bool = False) -> int:
    records = store.prune_dead()
    if as_json:
        print(json.dumps([
            {"id": r.tunnel_id, "backend": r.backend, "host": r.host,
             "port": r.port, "proxy_type": r.proxy_type, "pid": r.pid,
             "uptime_s": int(r.uptime()), "state": _record_state(r)}
            for r in records
        ], indent=2))
        return 0
    if not records:
        print("No active tunnels.")
        return 0
    print(f"{'ID':<10} {'BACKEND':<14} {'PORT':<6} {'PID':<8} {'UP':<8} STATE")
    for r in records:
        print(
            f"{r.tunnel_id:<10} {r.backend:<14} {r.port:<6} {r.pid:<8} "
            f"{_fmt_uptime(r.uptime()):<8} {_record_state(r)}"
        )
    return 0


def _print_session_conf_hint(port: int, selector: str) -> None:
    conf = proxychains.write_session_conf([("socks5", "127.0.0.1", port)], selector)
    print(f"[SUCCESS] Wrote proxychains config: {conf}")
    print(f"          Run through it:  proxychains4 -f {conf} <command>")
    print(f"          Or:              router.py pc {selector} -- <command>")


def _resolve_up_targets(tunnel_id, tag, all_):
    """Return the list of tunnels `up` should act on, or (None, error-rc)."""
    try:
        tunnels = load_tunnels()
    except ManifestError as exc:
        print(f"[ERROR] {exc}")
        return None, 1
    by_id = {t.id: t for t in tunnels}
    if all_:
        return tunnels, 0
    if tag:
        group = [t for t in tunnels if tag in t.tags]
        if not group:
            print(f"[ERROR] No tunnels tagged '{tag}'.")
            return None, 1
        return group, 0
    if tunnel_id:
        t = by_id.get(tunnel_id)
        if t is None:
            print(f"[ERROR] Proxy ID '{tunnel_id}' is not in the manifest.")
            return None, 1
        return [t], 0
    print("[ERROR] Give a tunnel id, --tag, or --all.")
    return None, 1


def do_up(tunnel_id, port, *, check: bool, proxychain: bool, system_conf: bool,
          force: bool, store: Store, tag=None, all_=False, dry_run=False) -> int:
    targets, rc = _resolve_up_targets(tunnel_id, tag, all_)
    if targets is None:
        return rc

    if dry_run:
        for t in targets:
            try:
                print(f"{t.id}: {runner.preview(t)}")
            except (BackendError, ValueError) as exc:
                print(f"{t.id}: [ERROR] {exc}")
        return 0

    group = len(targets) > 1 or bool(tag) or all_
    failures = 0
    for t in targets:
        # In group mode each tunnel auto-picks its port; a single `up` honours -p.
        tport = "auto" if group else port
        failures += _up_one(t, tport, check=check, proxychain=proxychain,
                            system_conf=system_conf, force=force, store=store,
                            quiet=group)
    if group:
        print(f"[INFO] Brought up {len(targets) - failures}/{len(targets)} tunnel(s).")
        return 1 if failures == len(targets) else 0
    return failures  # single tunnel: 0 ok, 1 failed


def _up_one(tunnel, port, *, check: bool, proxychain: bool, system_conf: bool,
            force: bool, store: Store, quiet: bool = False) -> int:
    try:
        result = launch(tunnel, port, check=check, force=force, store=store)
    except (LaunchError, BackendError, SecretError, ValueError) as exc:
        print(f"[ERROR] {tunnel.id}: {exc}")
        return 1
    r = result.record
    if quiet:
        where = f"{r.host}:{r.port}" if r.pid else f"{r.proxy_type}://{r.host}:{r.port}"
        print(f"[OK] {r.tunnel_id} -> {where}")
        return 0
    if r.pid == 0:  # static upstream
        print(f"[SUCCESS] Upstream '{r.tunnel_id}' registered: "
              f"{r.proxy_type}://{r.host}:{r.port}")
    else:
        print(
            f"[SUCCESS] Tunnel '{r.tunnel_id}' up on {r.host}:{r.port} "
            f"(pid {r.pid}, probe: {result.probe_detail})"
        )
        print(f"          Logs: {r.log_path}")
    for note in result.notes:
        print(f"          Route: {note}")
    if r.proxy_type == "tun":
        print("          (ligolo routes via TUN; start the tunnel and add routes "
              "in the ligolo session, then use the route hints above.)")
    if system_conf:
        proxychains.system_add(r.port)
    elif proxychain:
        _print_session_conf_hint(r.port, r.tunnel_id)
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
            audit.log_event("down", tunnel_id=r.tunnel_id, backend=r.backend,
                            host=r.host, port=r.port)
        print(f"[INFO] Stopped {len(records)} tunnel(s).")
        return 0
    matches = store.find(selector)
    if not matches:
        print(f"[INFO] No tracked tunnel matches '{selector}'.")
        return 1
    for r in matches:
        store.stop(r)
        audit.log_event("down", tunnel_id=r.tunnel_id, backend=r.backend,
                        host=r.host, port=r.port)
    print(f"[INFO] Stopped {len(matches)} tunnel(s) matching '{selector}'.")
    return 0


def do_conf(selector: str, store: Store) -> int:
    try:
        conf_path, specs = chainrun.write_conf(selector, store)
    except ChainError as exc:
        print(f"[ERROR] {exc}")
        return 1
    joined = ", ".join(f"{t}://{h}:{p}" for t, h, p in specs)
    print(f"[SUCCESS] Wrote proxychains config for {joined}: {conf_path}")
    print(f"          proxychains4 -f {conf_path} <command>")
    return 0


def do_pc(selector: str, command: list[str], store: Store) -> int:
    try:
        return chainrun.run_through(selector, command, store)
    except ChainError as exc:
        print(f"[ERROR] {exc}")
        return 1


def do_watch(ids: list[str], interval: float, store: Store,
             alert_url: str | None = None) -> int:
    try:
        load_tunnels()  # fail fast on a broken manifest
    except ManifestError as exc:
        print(f"[ERROR] {exc}")
        return 1
    health.watch(ids, interval=interval, store=store, alert_url=alert_url)
    return 0


def do_report(fmt: str) -> int:
    print(audit.render(fmt), end="")
    return 0


def do_teardown(system: bool, store: Store) -> int:
    result = ops.teardown(store, system=system)
    print(f"[INFO] Stopped {result.stopped} tunnel(s); "
          f"removed {len(result.removed_configs)} config file(s)"
          f"{'; cleaned system config' if result.cleaned_system else ''}.")
    return 0


def do_rotate(selector: str | None, tag: str | None, listen: str,
              strategy: str, store: Store) -> int:
    tunnels = []
    if tag:
        try:
            tunnels = load_tunnels()
        except ManifestError as exc:
            print(f"[ERROR] {exc}")
            return 1
    try:
        upstreams = rotation.select_upstreams(selector, tag, store, tunnels)
    except rotation.RotationError as exc:
        print(f"[ERROR] {exc}")
        return 1
    rotation.run(listen, upstreams, strategy=strategy)
    return 0


def do_doctor() -> int:
    rows = ops.doctor()
    print(f"{'TOOL':<14} {'STATUS':<10} NEEDED BY")
    missing = 0
    for r in rows:
        status = "ok" if r.path else "MISSING"
        if not r.path:
            missing += 1
        print(f"{r.tool:<14} {status:<10} {r.needed_by}")
    if missing:
        print(f"\n{missing} tool(s) missing. Backends needing them won't work "
              "until installed.")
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
                        help="Write a safe per-session proxychains config.")
    parser.add_argument("--system-conf", action="store_true",
                        help="Edit /etc/proxychains4.conf in place (needs perms).")
    parser.add_argument("--clean", action="store_true",
                        help="Remove all #router_tunnel entries from the system config.")
    parser.add_argument("--force", action="store_true",
                        help="Start even if the tunnel's expires date has passed.")
    args = parser.parse_args(argv)
    store = Store()

    if args.killall:
        return do_down("all", store)
    if args.list:
        do_list()
    rc = 0
    if args.proxy_id and args.port:
        rc = do_up(args.proxy_id, args.port, check=not args.no_check,
                   proxychain=args.proxychain, system_conf=args.system_conf,
                   force=args.force, store=store)
    elif args.proxy_id or args.port:
        print("[ERROR] Both --proxy-id and --port are required to start a tunnel.")
        rc = 1
    if args.clean:
        proxychains.system_clean()
    return rc


# ---------- subcommand mode ----------

def _run_subcommands(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="router.py",
        description="proxy_router: manage pivot tunnels for authorized engagements.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="Show tunnels defined in the manifest.")
    p_list.add_argument("--json", action="store_true", help="Output JSON.")

    p_up = sub.add_parser("up", help="Start a tunnel, a tagged group, or all.")
    p_up.add_argument("id", nargs="?", help="Tunnel ID from the manifest.")
    p_up.add_argument("--tag", help="Start every tunnel with this tag.")
    p_up.add_argument("--all", action="store_true", help="Start every tunnel.")
    p_up.add_argument("-p", "--port", default="auto",
                      help="Local port, or 'auto' (default). Single tunnel only.")
    p_up.add_argument("--no-check", action="store_true",
                      help="Skip the pre-flight reachability probe.")
    p_up.add_argument("--dry-run", action="store_true",
                      help="Print the command(s) that would run, without launching.")
    p_up.add_argument("--proxychain", action="store_true",
                      help="Write a safe per-session proxychains config.")
    p_up.add_argument("--system-conf", action="store_true",
                      help="Edit /etc/proxychains4.conf in place (needs perms).")
    p_up.add_argument("--force", action="store_true",
                      help="Start even if the tunnel's expires date has passed.")

    p_down = sub.add_parser("down", help="Stop a tunnel by id, port, or 'all'.")
    p_down.add_argument("selector", help="Tunnel id, port, or 'all'.")

    p_status = sub.add_parser("status", help="Show running tunnels this tool started.")
    p_status.add_argument("--json", action="store_true", help="Output JSON.")

    p_conf = sub.add_parser("conf", help="Write a proxychains config for a tunnel.")
    p_conf.add_argument("selector", help="Tunnel id or port of a running tunnel.")

    p_pc = sub.add_parser(
        "pc", help="Run a command through a tunnel: pc <id> -- <command ...>")
    p_pc.add_argument("selector",
                      help="Tunnel id/port, or a comma-separated chain (a,b).")
    p_pc.add_argument("cmd", nargs=argparse.REMAINDER,
                      help="Command to run (prefix with --).")

    p_watch = sub.add_parser("watch", help="Keep tunnels alive, restart dead ones.")
    p_watch.add_argument("ids", nargs="+", help="Tunnel ids to keep up.")
    p_watch.add_argument("--interval", type=float, default=30.0,
                         help="Seconds between checks (default 30).")
    p_watch.add_argument("--alert-url", default=None,
                         help="Slack-compatible webhook for restart/expiry alerts "
                              "(or set PROXY_ROUTER_ALERT_URL).")

    p_report = sub.add_parser("report", help="Print the engagement audit log.")
    p_report.add_argument("--format", choices=["md", "csv"], default="md",
                          help="Output format (default md).")

    p_teardown = sub.add_parser("teardown", help="Stop all tunnels and clean up.")
    p_teardown.add_argument("--system-conf", action="store_true",
                            help="Also clean /etc/proxychains4.conf entries.")

    sub.add_parser("doctor", help="Check which backend tools are installed.")

    p_rot = sub.add_parser(
        "rotate", help="Expose one SOCKS5 port that rotates across a tunnel group.")
    p_rot.add_argument("selector", nargs="?",
                       help="Comma-separated tunnel ids (or use --tag).")
    p_rot.add_argument("--tag", help="Rotate across all running tunnels with this tag.")
    p_rot.add_argument("--listen", default="127.0.0.1:1090",
                       help="Local address to listen on (default 127.0.0.1:1090).")
    p_rot.add_argument("--strategy", choices=["roundrobin", "random"],
                       default="roundrobin", help="Rotation strategy.")

    args = parser.parse_args(argv)
    store = Store()

    if args.command == "list":
        return do_list(args.json)
    if args.command == "status":
        return do_status(store, args.json)
    if args.command == "up":
        return do_up(args.id, args.port, check=not args.no_check,
                     proxychain=args.proxychain, system_conf=args.system_conf,
                     force=args.force, store=store, tag=args.tag, all_=args.all,
                     dry_run=args.dry_run)
    if args.command == "down":
        return do_down(args.selector, store)
    if args.command == "conf":
        return do_conf(args.selector, store)
    if args.command == "pc":
        command = args.cmd
        if command and command[0] == "--":
            command = command[1:]
        return do_pc(args.selector, command, store)
    if args.command == "watch":
        return do_watch(args.ids, args.interval, store, alert_url=args.alert_url)
    if args.command == "report":
        return do_report(args.format)
    if args.command == "teardown":
        return do_teardown(args.system_conf, store)
    if args.command == "doctor":
        return do_doctor()
    if args.command == "rotate":
        return do_rotate(args.selector, args.tag, args.listen, args.strategy, store)
    return 2


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        _run_subcommands(["-h"])
        return 0
    # First token picks the mode: a known subcommand, else the legacy flags.
    if argv[0] in SUBCOMMANDS:
        return _run_subcommands(argv)
    return _run_legacy(argv)


if __name__ == "__main__":
    raise SystemExit(main())
