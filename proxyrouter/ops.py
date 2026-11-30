"""Teardown and environment checks (Phase 5)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass

from . import audit, paths, proxychains
from .state import Store


@dataclass
class TeardownResult:
    stopped: int
    removed_configs: list[str]
    cleaned_system: bool


def teardown(store: Store | None = None, *, system: bool = False) -> TeardownResult:
    """Stop every tracked tunnel, remove generated configs, optionally clean /etc."""
    store = store or Store()
    records = store.records()
    for r in records:
        store.stop(r)
        audit.log_event("down", tunnel_id=r.tunnel_id, backend=r.backend,
                        host=r.host, port=r.port, detail="teardown")

    removed: list[str] = []
    for conf in paths.state_dir().glob("proxychains-*.conf"):
        try:
            conf.unlink()
            removed.append(str(conf))
        except OSError:
            pass

    if system:
        proxychains.system_clean()
    audit.log_event("teardown", detail=f"stopped {len(records)}")
    return TeardownResult(stopped=len(records), removed_configs=removed,
                          cleaned_system=system)


@dataclass
class ToolStatus:
    tool: str
    path: str | None
    needed_by: str


def doctor() -> list[ToolStatus]:
    """Report which backend tools are installed."""
    checks = [
        ("python3", "Neo-reGeorg"),
        ("ssh", "ssh backend"),
        ("sshpass", "ssh backend (password auth)"),
        ("chisel", "chisel backend"),
        ("frpc", "frp backend"),
        ("wg-quick", "wireguard backend"),
        ("proxychains4", "pc / conf"),
    ]
    out = []
    for tool, needed_by in checks:
        out.append(ToolStatus(tool=tool, path=shutil.which(tool), needed_by=needed_by))

    # Neo-reGeorg is a path, not a PATH binary.
    neoreg = paths.regeorg_path() / "neoreg.py"
    out.append(ToolStatus(
        tool="neoreg.py",
        path=str(neoreg) if neoreg.exists() else None,
        needed_by="Neo-reGeorg backend",
    ))
    return out
