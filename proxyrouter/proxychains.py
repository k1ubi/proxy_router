"""System proxychains config editing (kept for backward compatibility).

NOTE: the safe redesign (per-session config files, backups, atomic writes, no
root edits) is Phase 2. This module preserves the original ``--proxychain`` /
``--clean`` behaviour so Phase 0/1 does not break existing workflows.
"""

from __future__ import annotations

import os

CONFIG_PATH = "/etc/proxychains4.conf"
MARKER = "#router_tunnel"


def add_tunnel(port: int, config_path: str = CONFIG_PATH) -> None:
    entry = f"socks5 127.0.0.1 {port} {MARKER}\n"
    if not os.access(config_path, os.W_OK):
        print(f"[ERROR] No write permission for {config_path}. Run as root or use sudo.")
        return
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            if entry.strip() in fh.read():
                print(f"[INFO] Proxy entry already exists in {config_path}.")
                return
        with open(config_path, "a", encoding="utf-8") as fh:
            fh.write(entry)
        print(f"[SUCCESS] Added proxy to {config_path}: {entry.strip()}")
    except OSError as exc:
        print(f"[ERROR] Failed to update {config_path}: {exc}")


def clean(config_path: str = CONFIG_PATH) -> None:
    if not os.access(config_path, os.W_OK):
        print(f"[ERROR] No write permission for {config_path}. Run as root or use sudo.")
        return
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
        kept = [ln for ln in lines if not ln.strip().endswith(MARKER)]
        with open(config_path, "w", encoding="utf-8") as fh:
            fh.writelines(kept)
        print(f"[SUCCESS] Removed all {MARKER} entries from proxychains config.")
    except OSError as exc:
        print(f"[ERROR] Failed to clean {config_path}: {exc}")
