"""Tunnel state store.

Phase 1: the old tool forgot everything once it spawned a process, so it had no
``status``, no per-tunnel stop, and ``--killall`` had to pattern-match every
``neoreg.py`` on the host. Here we persist what we started (PID, port, backend,
start time, log path) and stop only our own PIDs.

Liveness is checked against the recorded PID. ``psutil`` is used when available
for an exact process match; otherwise we fall back to ``os.kill(pid, 0)``.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import paths

try:  # optional, nicer process handling when present
    import psutil  # type: ignore
except Exception:  # pragma: no cover - psutil missing
    psutil = None


@dataclass
class TunnelRecord:
    tunnel_id: str
    backend: str
    port: int
    pid: int
    started_at: float
    log_path: str
    cmd0: str = ""  # argv[0..] joined, masked; used as a sanity check on reuse
    host: str = "127.0.0.1"  # endpoint host for the proxychains entry
    proxy_type: str = "socks5"  # proxychains proxy type (socks5/http/...)
    # For process-less backends that activate external state (e.g. WireGuard via
    # wg-quick): the command to run on `down` to deactivate it. Empty otherwise.
    teardown_cmd: list = field(default_factory=list)

    def uptime(self) -> float:
        return max(0.0, time.time() - self.started_at)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        # A static upstream (no process) records pid 0; it is never "alive",
        # and os.kill(0, ...) would hit our own process group, so guard it.
        return False
    if psutil is not None:
        try:
            proc = psutil.Process(pid)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or paths.state_file()

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # atomic within the same directory

    def records(self) -> list[TunnelRecord]:
        return [TunnelRecord(**row) for row in self._read()]

    def add(self, record: TunnelRecord) -> None:
        rows = self._read()
        rows.append(asdict(record))
        self._write(rows)

    def prune_dead(self) -> list[TunnelRecord]:
        """Drop records whose process is gone. Returns the survivors.

        Records with pid <= 0 are static upstreams (no process); they are kept
        until explicitly removed with ``down``.
        """
        alive = [r for r in self.records() if r.pid <= 0 or _pid_alive(r.pid)]
        self._write([asdict(r) for r in alive])
        return alive

    def find(self, selector: str) -> list[TunnelRecord]:
        """Match by tunnel id or by port (as a string)."""
        out = []
        for r in self.records():
            if r.tunnel_id == selector or str(r.port) == selector:
                out.append(r)
        return out

    def remove(self, record: TunnelRecord) -> None:
        rows = [
            row for row in self._read()
            if not (row.get("pid") == record.pid and row.get("port") == record.port)
        ]
        self._write(rows)

    def stop(self, record: TunnelRecord, grace: float = 3.0) -> bool:
        """Terminate only this record's PID (TERM, then KILL). Never host-wide.

        A process-less record (pid <= 0) that carries a ``teardown_cmd`` — e.g.
        WireGuard, torn down with ``wg-quick down`` — has that command run
        instead; failures are reported but still drop the record.
        """
        if record.pid <= 0 and record.teardown_cmd:
            try:
                result = subprocess.run(
                    list(record.teardown_cmd), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                )
                if result.returncode != 0:
                    detail = (result.stderr or b"").decode("utf-8", "replace").strip()
                    print(f"[WARN] Teardown of '{record.tunnel_id}' exited "
                          f"{result.returncode}: {detail}")
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"[WARN] Teardown of '{record.tunnel_id}' failed: {exc}")
            self.remove(record)
            return True
        if _pid_alive(record.pid):
            try:
                os.kill(record.pid, signal.SIGTERM)
            except OSError:
                pass
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline and _pid_alive(record.pid):
                time.sleep(0.1)
            if _pid_alive(record.pid):
                try:
                    os.kill(record.pid, signal.SIGKILL)
                except OSError:
                    pass
        self.remove(record)
        return True

    @staticmethod
    def is_alive(record: TunnelRecord) -> bool:
        return _pid_alive(record.pid)
