"""Launch, verify and stop tunnels.

Phase 0: launch output goes to a per-tunnel log file (not devnull), the command
line is masked before printing, and after launch we wait for the SOCKS port to
actually open instead of assuming success. Phase 1: a state record is written on
success so the tunnel can be listed, stopped individually and reported on.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field

from . import audit, backends, expiry, paths, ports, secrets
from .manifest import Tunnel
from .state import Store, TunnelRecord


class LaunchError(Exception):
    pass


@dataclass
class LaunchResult:
    record: TunnelRecord
    ready: bool
    probe_detail: str
    notes: list[str] = field(default_factory=list)


def _tail(path, lines: int = 15) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])
    except OSError:
        return "(no log output captured)"


def preview(tunnel: Tunnel) -> str:
    """The masked command (or a description) ``up`` would run, without launching."""
    backend = backends.get(tunnel.type)
    if not backend.spawns_process:
        if hasattr(backend, "setup_command"):
            try:
                key = secrets.resolve_secret(tunnel.psw)
            except Exception:
                key = None
            return secrets.masked_command(backend.setup_command(tunnel, key), key)
        proxy_type, host, remote_port = backend.proxy_spec(tunnel, 0)
        return f"(static {proxy_type} upstream {host}:{remote_port}; nothing spawned)"
    try:
        key = secrets.resolve_secret(tunnel.psw)
    except Exception:
        key = None
    port = (backend.proxy_spec(tunnel, 0)[2]
            if not backend.allocates_local_port else 0)
    command = backend.build_command(tunnel, port or 8080, key)
    return secrets.masked_command(command, key)


def _stop_existing(store: Store, tunnel_id: str) -> None:
    """Stop and drop any current record(s) for ``tunnel_id`` (exact id match)."""
    for stale in store.records():
        if stale.tunnel_id == tunnel_id:
            store.stop(stale)


def launch(
    tunnel: Tunnel,
    port: int | str,
    *,
    check: bool = True,
    ready_timeout: float = 8.0,
    force: bool = False,
    store: Store | None = None,
) -> LaunchResult:
    """Start ``tunnel`` on ``port`` (or 'auto'), verify it, and record it."""
    store = store or Store()
    backend = backends.get(tunnel.type)
    key = secrets.resolve_secret(tunnel.psw)

    # Engagement scope: refuse an expired tunnel unless explicitly forced.
    if not force and expiry.is_expired(tunnel.expires):
        raise LaunchError(
            f"Tunnel '{tunnel.id}' expired on {tunnel.expires}; "
            f"use --force to override if the date is wrong."
        )

    # Pre-flight reachability (honours per-tunnel TLS/header/proxy options).
    probe_detail = "skipped"
    if check:
        result = backend.probe(tunnel)
        probe_detail = result.detail
        if not result.ok:
            raise LaunchError(f"Tunnel '{tunnel.id}' unreachable: {result.detail}")

    # Backends that don't spawn a supervised process. Two kinds:
    #   * a static upstream: record the remote endpoint; nothing is run;
    #   * a one-shot activator (WireGuard via wg-quick): run a setup command
    #     now and keep the matching teardown command for `down`.
    if not backend.spawns_process:
        proxy_type, host, remote_port = backend.proxy_spec(tunnel, 0)
        # Replace any prior record first. For an activator this also tears the
        # old instance down (e.g. the wg interface) before bringing it back up,
        # since it binds a fixed name and the two can't coexist.
        _stop_existing(store, tunnel.id)

        teardown_cmd: list[str] = []
        detail = "static upstream"
        if hasattr(backend, "setup_command"):
            setup = backend.setup_command(tunnel, key)
            log_path = paths.log_dir() / f"{tunnel.id}-setup.log"
            print(f"Executing: {secrets.masked_command(setup, key)}")
            proc_env = {**os.environ, **(backend.spawn_env(tunnel, key) or {})}
            try:
                with open(log_path, "w", encoding="utf-8") as logfile:
                    done = subprocess.run(
                        setup, stdin=subprocess.DEVNULL, stdout=logfile,
                        stderr=subprocess.STDOUT, env=proc_env,
                    )
            except (OSError, subprocess.SubprocessError) as exc:
                raise LaunchError(
                    f"Failed to run setup for '{tunnel.id}': {exc}"
                ) from exc
            if done.returncode != 0:
                raise LaunchError(
                    f"Setup for '{tunnel.id}' exited with code {done.returncode} "
                    f"(wg-quick usually needs root).\n--- {log_path} ---\n"
                    f"{_tail(log_path)}"
                )
            teardown_cmd = backend.teardown_command(tunnel)
            detail = "tun activated"

        record = TunnelRecord(
            tunnel_id=tunnel.id, backend=backend.name, port=remote_port,
            pid=0, started_at=time.time(), log_path="", cmd0="",
            host=host, proxy_type=proxy_type, teardown_cmd=teardown_cmd,
        )
        store.add(record)
        audit.log_event("up", tunnel_id=tunnel.id, backend=backend.name,
                        host=host, port=remote_port, tags=tunnel.tags,
                        detail=detail)
        notes = backend.route_hints(tunnel) if hasattr(backend, "route_hints") else []
        return LaunchResult(record=record, ready=True, probe_detail=probe_detail,
                            notes=notes)

    if backend.allocates_local_port:
        # Resolve the local port (auto picks a free one from the default range).
        if port == "auto":
            chosen = ports.pick_free()
            if chosen is None:
                raise LaunchError("No free port available in the default range.")
            port = chosen
        else:
            port = int(port)
            if not ports.is_free(port):
                raise LaunchError(f"Port {port} is already in use.")
    else:
        # The backend binds its own fixed port (from its proxy_spec).
        port = backend.proxy_spec(tunnel, 0)[2]

    command = backend.build_command(tunnel, port, key)
    masked = secrets.masked_command(command, key)
    print(f"Executing: {masked}")

    log_path = paths.log_dir() / f"{tunnel.id}-{port}.log"
    try:
        logfile = open(log_path, "w", encoding="utf-8")
    except OSError as exc:
        raise LaunchError(f"Cannot open log file {log_path}: {exc}") from exc

    extra_env = backend.spawn_env(tunnel, key)
    proc_env = {**os.environ, **extra_env} if extra_env else None

    with logfile:
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=logfile,
                stderr=subprocess.STDOUT, close_fds=True, env=proc_env,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise LaunchError(f"Failed to start backend: {exc}") from exc

        # Give it a moment; if it died at once, surface the log instead of
        # pretending the launch worked.
        time.sleep(0.3)
        if proc.poll() is not None:
            raise LaunchError(
                f"Backend exited immediately (code {proc.returncode}).\n"
                f"--- {log_path} ---\n{_tail(log_path)}"
            )

        ready = backend.ready_check(tunnel, port, timeout=ready_timeout)

    if not ready:
        # Not ready in time: tear down our own process and report.
        try:
            proc.terminate()
        except OSError:
            pass
        raise LaunchError(
            f"Tunnel '{tunnel.id}' did not become ready on 127.0.0.1:{port} "
            f"within {ready_timeout:g}s.\n--- {log_path} ---\n{_tail(log_path)}"
        )

    proxy_type, host, _ = backend.proxy_spec(tunnel, port)
    record = TunnelRecord(
        tunnel_id=tunnel.id,
        backend=backend.name,
        port=port,
        pid=proc.pid,
        started_at=time.time(),
        log_path=str(log_path),
        cmd0=masked,
        host=host,
        proxy_type=proxy_type,
    )
    # Replace any prior record for this tunnel id before recording the new one.
    # Otherwise a second `up <id>` (or a `watch` restart of a hung-but-alive
    # tunnel) leaves two live records for one id, which makes `pc <id>` route
    # through a duplicated 2-hop chain and leaks the old process. We stop the
    # old one only now, with the replacement already confirmed ready.
    _stop_existing(store, tunnel.id)
    store.add(record)
    audit.log_event("up", tunnel_id=tunnel.id, backend=backend.name,
                    host=host, port=port, tags=tunnel.tags,
                    detail=f"probe: {probe_detail}")
    notes = backend.route_hints(tunnel) if hasattr(backend, "route_hints") else []
    return LaunchResult(record=record, ready=ready, probe_detail=probe_detail,
                        notes=notes)
